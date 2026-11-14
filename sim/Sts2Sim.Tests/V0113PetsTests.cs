using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Vec;
using ByrdpipRelic = Sts2Sim.Core.Relics.Byrdpip;
using WuppyMonster = Sts2Sim.Core.Monsters.Wuppy;
using WuppyRelic = Sts2Sim.Core.Relics.Wuppy;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.113.0 pet content: the WUPPY relic (Models.Relics/Wuppy.cs) with WUPPYS_LOYALTY_POWER (Models.Powers/WuppysLoyaltyPower.cs)
/// from WUPPY_IN_TROUBLE, the RESTORE and EVOLVE rest-site options (Entities.RestSite/RestoreRestSiteOption.cs,
/// EvolveRestSiteOption.cs) and the Byrdpip swoop counter (Models.Relics/Byrdpip.cs:357-387). Default tests run the v0.113.0
/// rules; [RulesVersion("0.111.0")] keeps the old ones.
/// </summary>
public static class V0113PetsTests
{
    private const string Encounter = "SLIMES_WEAK";

    private static RunState NewRun(ulong seed, int hp = 60)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, hp, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(seed), 0);
        player.PlayerRng = new PlayerRngSet(seed + 1);
        player.PlayerOdds = new PlayerOddsSet(player.PlayerRng, 0);
        player.RelicGrabBag = new RelicGrabBag(false);
        player.RelicGrabBag.Populate(rs, player, rs.Rng.UpFront);
        rs.SharedRelicGrabBag = new RelicGrabBag(true);
        rs.SharedRelicGrabBag.Populate(RelicGrabBag.SharedPoolRelics(rs), rs.Rng.UpFront);
        rs.Odds = new RunOddsSet(rs.Rng.UnknownMapPoint);
        foreach (var id in StartingDecks.Ironclad)
        {
            AddDeck(rs, id);
        }
        return rs;
    }

    private static CardInstance AddDeck(RunState rs, string id)
    {
        var player = rs.Players[0];
        var card = new CardInstance(CardRegistry.Get(id), rs.AllocateCardInstanceId());
        card.AttachTo(player);
        player.Deck.Add(card);
        return card;
    }

    private static WuppyRelic PlayWuppyInTrouble(RunState rs, int option)
    {
        var ev = new WuppyInTrouble();
        Assert.True(ev.IsAllowed(rs), "allowed before the player has a pet");
        ev.BeginEvent(rs, rs.Players[0], false);
        ev.ChooseOption(rs, option);
        return Assert.NotNull(rs.Players[0].GetRelic<WuppyRelic>(), "the event gives the WUPPY relic");
    }

    private static (CombatRoom Room, CombatState Cs) StartFight(RunState rs)
    {
        var room = new CombatRoom(EncounterRegistry.Get(Encounter));
        rs.CurrentRooms.Add(room);
        var cs = room.StartCombat(rs);
        return (room, cs);
    }

    private static void LeaveFight(RunState rs, CombatRoom room)
    {
        room.Exit(rs);
        rs.CurrentRooms.Clear();
    }

    private static MonsterState WuppyPet(CombatState cs)
        => Assert.NotNull(cs.Allies.OfType<MonsterState>().SingleOrDefault(m => m.MonsterId == WuppyMonster.MonsterIdEntry), "the WUPPY pet is on the player's side");

    private static ulong Hash(ICanonical value)
    {
        var w = new CanonicalWriter();
        value.WriteCanonical(w);
        return StateHasher.Hash(w.WrittenSpan);
    }

    // ---- WUPPY_IN_TROUBLE -> WUPPY relic ----

    public static void Test_V0113Pets_HelpImmediatelyGivesTheStrongWuppyAndAnInjury()
    {
        var rs = NewRun(31UL);
        var player = rs.Players[0];
        var relic = PlayWuppyInTrouble(rs, 0);
        Assert.Equal(WuppyRelic.StrongHp, relic.MaxHp, "WuppyInTrouble.cs ImmediateWuppyHp 60");
        Assert.Equal(60, relic.CurrentHp, "Wuppy.AfterObtained: CurrentHp = MaxHp when not set (:62-65)");
        Assert.True(relic.ShowCounter);
        Assert.Equal(60, relic.DisplayAmount);
        Assert.Equal(RelicStatus.Normal, relic.Status);
        Assert.Equal(60m, relic.DynamicVars.MaxHp.BaseValue);
        Assert.Equal(60m, relic.DynamicVars[WuppyRelic.CurrentHpVarKey].BaseValue);
        Assert.True(player.Deck.Any(c => c.Id == WuppyInTrouble.InjuryId), "HELP_IMMEDIATELY adds an Injury");
        Assert.True(relic.AddsPet);
        Assert.False(new WuppyInTrouble().IsAllowed(rs), "a player with an event pet does not see the event again");
        Assert.False(rs.Fidelity.Entries.Any(e => e.Site.Contains(WuppyRelic.RelicId, StringComparison.Ordinal)), "the relic is ported (no unported-relic fidelity flag)");
    }

    public static void Test_V0113Pets_BeCautiousGivesTheWeakWuppy()
    {
        var rs = NewRun(32UL);
        var relic = PlayWuppyInTrouble(rs, 1);
        Assert.Equal(WuppyRelic.WeakHp, relic.MaxHp);
        Assert.Equal(30, relic.CurrentHp);
        Assert.Equal(57, rs.Players[0].CurrentHp, "5% of 60 HP");
    }

    // ---- across fights: summon, redirect, HP carry-over, death, revival only at the rest site ----

    public static void Test_V0113Pets_WuppySoaksPoweredHitsAndKeepsItsHpAcrossFights()
    {
        var rs = NewRun(33UL);
        var player = rs.Players[0];
        var relic = PlayWuppyInTrouble(rs, 0);

        var (room, cs) = StartFight(rs);
        var pet = WuppyPet(cs);
        Assert.Equal(60, pet.MaxHp, "the pet takes the relic's MaxHp (SummonPet SetMaxHp)");
        Assert.Equal(60, pet.CurrentHp, "and its CurrentHp");
        Assert.Equal(player.CombatId, pet.PetOwnerId);
        Assert.True(player.PetIds.Contains(pet.CombatId));
        Assert.True(pet.HasPower<WuppysLoyaltyPower>(), "WUPPYS_LOYALTY_POWER on the pet");
        Assert.Equal(relic.CombatWuppyId, pet.CombatId);

        var enemy = cs.Monsters[0];
        player.Block = 5;
        int hp = player.CurrentHp;
        var results = CreatureCmd.Damage(cs, player, 10m, ValueProp.Move, enemy, null, null);
        Assert.True(ReferenceEquals(pet, results[0].Receiver), "a powered attack on the owner hits the pet first");
        Assert.Equal(50, pet.CurrentHp);
        Assert.Equal(5, player.Block, "before block: the owner's block is untouched");
        Assert.Equal(hp, player.CurrentHp);
        Assert.Equal(50, relic.CurrentHp, "Wuppy.AfterCurrentHpChanged writes the pet's HP back (:436-444)");

        CreatureCmd.Damage(cs, player, 4m, ValueProp.Unblockable | ValueProp.Unpowered, null, null, null);
        Assert.Equal(50, pet.CurrentHp, "unpowered damage is not redirected");
        Assert.Equal(hp - 4, player.CurrentHp);
        LeaveFight(rs, room);

        (room, cs) = StartFight(rs);
        pet = WuppyPet(cs);
        Assert.Equal(60, pet.MaxHp);
        Assert.Equal(50, pet.CurrentHp, "the pet's HP carries over to the next fight");

        player.Block = 0;
        hp = player.CurrentHp;
        results = CreatureCmd.Damage(cs, player, 70m, ValueProp.Move, cs.Monsters[0], null, null);
        Assert.True(pet.IsDead, "a 70 hit kills the 50 HP pet");
        Assert.Equal(hp - 20, player.CurrentHp, "the overkill reaches the owner");
        Assert.Equal(0, relic.CurrentHp);
        Assert.Equal(RelicStatus.Disabled, relic.Status, "CurrentHp 0 -> Disabled (:365)");
        Assert.True(cs.Allies.Contains(pet), "the dead pet stays in combat (ShouldCreatureBeRemovedFromCombatAfterDeath false)");
        Assert.True(pet.HasPower<WuppysLoyaltyPower>(), "and keeps the power (ShouldPowerBeRemovedAfterOwnerDeath false)");
        hp = player.CurrentHp;
        results = CreatureCmd.Damage(cs, player, 6m, ValueProp.Move, cs.Monsters[0], null, null);
        Assert.Equal(1, results.Count, "a dead pet no longer redirects");
        Assert.Equal(hp - 6, player.CurrentHp);
        LeaveFight(rs, room);

        (room, cs) = StartFight(rs);
        pet = WuppyPet(cs);
        Assert.True(pet.IsDead, "a pet at 0 HP is summoned dead: nothing revives it between fights");
        Assert.Equal(0, relic.CurrentHp);
        LeaveFight(rs, room);

        var rest = new RestSiteRoom();
        rs.CurrentRooms.Add(rest);
        rest.Enter(rs);
        Assert.SequenceEqual(new[] { "HEAL", "SMITH", "RESTORE" }, rest.Options.Select(o => o.OptionId));
        var restore = rest.Options[2];
        Assert.True(restore.IsEnabled, "RESTORE is enabled while CurrentHp < MaxHp");
        Assert.True(rest.ChooseOption(rs, 2));
        Assert.Equal(60, relic.CurrentHp, "RESTORE sets CurrentHp = MaxHp");
        Assert.Equal(RelicStatus.Normal, relic.Status);
        Assert.False(new RestoreRestSiteOption(player).IsEnabled, "disabled at full HP");
        rest.Exit(rs);
        rs.CurrentRooms.Clear();

        (room, cs) = StartFight(rs);
        pet = WuppyPet(cs);
        Assert.True(pet.IsAlive, "restored");
        Assert.Equal(60, pet.CurrentHp);
        var clone = rs.DeepClone();
        Assert.Equal(Hash(rs), Hash(clone), "run clone with the relic hashes equal");
        LeaveFight(rs, room);
    }

    public static void Test_V0113Pets_RestoreIsOfferedOnceAndOnlyToTheOwner()
    {
        var rs = NewRun(34UL);
        var player = rs.Players[0];
        var relic = PlayWuppyInTrouble(rs, 1);
        var options = new List<RestSiteOption> { new HealRestSiteOption(player) };
        Assert.True(relic.TryModifyRestSiteOptions(rs, player, options));
        Assert.False(relic.TryModifyRestSiteOptions(rs, player, options), "one RESTORE even with two Wuppys (:452-455)");
        Assert.Equal(1, options.Count(o => o is RestoreRestSiteOption));
        Assert.False(options.Single(o => o is RestoreRestSiteOption).IsEnabled, "a full-HP Wuppy cannot be restored");
        var other = new PlayerState(7, StartingDecks.IroncladCharacterId, 50, 50, 3);
        Assert.False(relic.TryModifyRestSiteOptions(rs, other, new List<RestSiteOption>()), "another player's rest site");
    }

    public static void Test_V0113Pets_WuppySavedPropertiesAreCurrentHpThenMaxHp()
    {
        var rs = NewRun(35UL);
        var relic = PlayWuppyInTrouble(rs, 1);
        relic.CurrentHp = 12;
        var props = Assert.NotNull(RunExporter.ToSavedProperties(relic));
        Assert.SequenceEqual(new[] { "CurrentHp:12", "MaxHp:30" }, props.Ints.Select(kv => $"{kv.Key}:{kv.Value}"));
    }

    // ---- BYRDPIP -> BYRDINE ----

    private static (CombatState Cs, ByrdpipRelic Relic) ByrdpipCombat(RunState rs)
    {
        var relic = (ByrdpipRelic)RelicRegistry.Create(ByrdpipRelic.RelicId);
        RelicCmd.Obtain(rs, relic, rs.Players[0]);
        var (_, cs) = StartFight(rs);
        return (cs, relic);
    }

    private static void PlaySwoop(CombatState cs, ByrdpipRelic relic, string cardId = ByrdpipRelic.ByrdSwoopCardId)
    {
        var card = new CardInstance(CardRegistry.Get(cardId), cs.AllocateCardInstanceId());
        card.AttachTo(cs.Player);
        relic.AfterCardPlayed(cs, new CardPlay(cs, card, null));
    }

    public static void Test_V0113Pets_ByrdpipCountsSwoopsUpToSixThenOffersEvolve()
    {
        var rs = NewRun(36UL);
        var (cs, relic) = ByrdpipCombat(rs);
        Assert.True(relic.ShowCounter, "v0.113.0 Byrdpip shows a counter (:292)");
        Assert.Equal(0, relic.DisplayAmount);
        PlaySwoop(cs, relic, "STRIKE_IRONCLAD");
        Assert.Equal(0, relic.SwoopsPlayed, "only BYRD_SWOOP counts");
        for (int i = 0; i < 8; i++)
        {
            PlaySwoop(cs, relic);
        }
        Assert.Equal(6, relic.SwoopsPlayed, "capped at 6 (:367-370)");
        Assert.Equal(6, relic.DisplayAmount);
        Assert.Equal(RelicStatus.Active, relic.Status);
        rs.Combat = null;
        rs.CurrentRooms.Clear();

        var swoop = AddDeck(rs, ByrdpipRelic.ByrdSwoopCardId);
        relic.Skin = "version3";
        int slot = rs.Players[0].Relics.IndexOf(relic);
        var rest = new RestSiteRoom();
        rs.CurrentRooms.Add(rest);
        rest.Enter(rs);
        Assert.SequenceEqual(new[] { "HEAL", "SMITH", "EVOLVE" }, rest.Options.Select(o => o.OptionId));
        Assert.True(rest.ChooseOption(rs, 2));
        var player = rs.Players[0];
        Assert.Null(player.GetRelic<ByrdpipRelic>(), "Byrdpip is replaced");
        var byrdine = Assert.NotNull(player.GetRelic<Byrdine>());
        Assert.Equal(slot, player.Relics.IndexOf(byrdine), "RelicCmd.Replace keeps the slot");
        Assert.Equal("hair/v3", byrdine.Hair, "Hair = Skin with version -> hair/v (EvolveRestSiteOption.cs:236-240)");
        Assert.False(player.Deck.Contains(swoop));
        Assert.Equal(1, player.Deck.Count(c => c.Id == Byrdine.GodByrdCardId), "Byrdine's pickup turns the deck's BYRD_SWOOP into GOD_BYRD");
    }

    public static void Test_V0113Pets_NoEvolveBeforeSixSwoops()
    {
        var rs = NewRun(37UL);
        var (cs, relic) = ByrdpipCombat(rs);
        for (int i = 0; i < 5; i++)
        {
            PlaySwoop(cs, relic);
        }
        rs.Combat = null;
        rs.CurrentRooms.Clear();
        var options = new List<RestSiteOption>();
        Assert.False(relic.TryModifyRestSiteOptions(rs, rs.Players[0], options));
        Assert.Equal(0, options.Count);
        relic.SwoopsPlayed = 6;
        Assert.True(relic.TryModifyRestSiteOptions(rs, rs.Players[0], options));
        Assert.True(options[0] is EvolveRestSiteOption);
        Assert.False(relic.TryModifyRestSiteOptions(rs, new PlayerState(7, StartingDecks.IroncladCharacterId, 50, 50, 3), new List<RestSiteOption>()), "owner only");
    }

    public static void Test_V0113Pets_ByrdpipSwoopsPlayedIsSavedWhenNonZero()
    {
        var relic = new ByrdpipRelic { Skin = "version2" };
        var props = Assert.NotNull(RunExporter.ToSavedProperties(relic));
        Assert.Equal(0, props.Ints.Count, "SwoopsPlayed 0 is not written (identical to a v0.111.0 export)");
        relic.SwoopsPlayed = 4;
        props = Assert.NotNull(RunExporter.ToSavedProperties(relic));
        Assert.SequenceEqual(new[] { "SwoopsPlayed:4" }, props.Ints.Select(kv => $"{kv.Key}:{kv.Value}"));
        Assert.SequenceEqual(new[] { "Skin:version2" }, props.Strings.Select(kv => $"{kv.Key}:{kv.Value}"));
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113Pets_V0111ByrdpipHasNoCounterAndNoEvolve()
    {
        var rs = NewRun(38UL);
        Assert.False(rs.IsV0113, "v0.111.0 rules");
        var (cs, relic) = ByrdpipCombat(rs);
        for (int i = 0; i < 7; i++)
        {
            PlaySwoop(cs, relic);
        }
        Assert.Equal(0, relic.SwoopsPlayed, "v0.111.0 Byrdpip does not count");
        Assert.False(relic.ShowCounter, "and shows no counter");
        Assert.Equal(RelicStatus.Normal, relic.Status);
        rs.Combat = null;
        rs.CurrentRooms.Clear();
        relic.SwoopsPlayed = 6;
        var rest = new RestSiteRoom();
        rs.CurrentRooms.Add(rest);
        rest.Enter(rs);
        Assert.SequenceEqual(new[] { "HEAL", "SMITH" }, rest.Options.Select(o => o.OptionId), "no EVOLVE on v0.111.0");
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113Pets_V0111ByrdpipCanonicalBytesUnchanged()
    {
        // A v0.111.0 Byrdpip writes no extra canonical state (v0.111.0 hashes and goldens unchanged).
        var rs = NewRun(39UL);
        var (_, relic) = ByrdpipCombat(rs);
        var w = new CanonicalWriter();
        relic.WriteCanonical(w);
        var bare = new ByrdpipRelic();
        bare.AttachTo(rs.Players[0]);
        bare.FloorAddedToDeck = relic.FloorAddedToDeck;
        var w2 = new CanonicalWriter();
        bare.WriteCanonical(w2);
        Assert.True(w.WrittenSpan.SequenceEqual(w2.WrittenSpan), "the obtained-and-summoned Byrdpip writes the same bytes as a bare one");
    }

    // ---- registration and vocabulary ----

    public static void Test_V0113Pets_NewModelsAreVersionExclusiveAndRegistered()
    {
        Assert.True(RelicRegistry.Models.Contains(WuppyRelic.RelicId));
        Assert.Equal(WuppyRelic.RelicId, DeterministicHash.Slugify(typeof(WuppyRelic).Name));
        Assert.False(GameVersions.IsIncluded(typeof(WuppyRelic), GameVersions.V0111));
        Assert.True(GameVersions.IsIncluded(typeof(WuppyRelic), GameVersions.V0113));
        Assert.Equal(RelicRarity.Event, new WuppyRelic().Rarity);
        Assert.True(PowerRegistry.AllIds.Contains(WuppysLoyaltyPower.PowerId));
        Assert.Equal(WuppysLoyaltyPower.PowerId, DeterministicHash.Slugify(nameof(WuppysLoyaltyPower)));
        Assert.False(GameVersions.IsIncluded(typeof(WuppysLoyaltyPower), GameVersions.V0111));
        var power = new WuppysLoyaltyPower();
        Assert.Equal(PowerType.Buff, power.Type);
        Assert.Equal(PowerStackType.Single, power.StackType);
    }

    public static void Test_V0113Pets_RestOptionVocabularyAppendsEvolveAndRestore()
    {
        var names = Vocab.RestOptions.Names;
        Assert.SequenceEqual(new[] { "", "?", "CLONE", "COOK", "DIG", "HATCH", "HEAL", "KINDLE", "LIFT", "MEND", "SMITH", "EVOLVE", "RESTORE" }, names,
            "the v0.111.0 indices stay; EVOLVE and RESTORE are appended");
        Assert.Equal(11, Vocab.RestOption("EVOLVE"));
        Assert.Equal(12, Vocab.RestOption("RESTORE"));
        Assert.Equal(0, Vocab.RestOptions.Tail.Count);
        Assert.True(Vocab.Relics.Index(WuppyRelic.RelicId) > 1, "WUPPY relic pinned");
        Assert.True(Vocab.Powers.Index(WuppysLoyaltyPower.PowerId) > 1, "WUPPYS_LOYALTY_POWER pinned");
        Assert.True(Vocab.Monsters.Index(WuppyMonster.MonsterIdEntry) > 1, "WUPPY monster pinned");
    }
}

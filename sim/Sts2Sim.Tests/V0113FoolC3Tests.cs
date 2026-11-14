using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Potions;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Fool content batch C3 (v0.113.0): Aim and arrow powers, the Fool's Aim relics and PRECISION_POTION. Every expected value comes
/// from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.{Cards,Powers,Relics,Potions}/&lt;Class&gt;.cs (see the comment in each
/// def). Scaffolding as in V0113FoolKernelCrossTests: a bare CombatState with IsInProgress, idle dummy monsters, CardCmd.AutoPlay.
/// </summary>
public static class V0113FoolC3Tests
{
    private static readonly MonsterDouble DummyDef = new();

    // ---------------------------------------------------------------- registration

    public static void Test_V0113FoolC3_CardRegistration()
    {
        var cs = NewCombat();
        AddMonster(cs);
        // id, class, cost, type, rarity, costsX, keywords, var keys (in the game's CanonicalVars order) and their base values
        CheckCard<Archery>(cs, Archery.CardId, 1, CardType.Power, CardRarity.Uncommon, false, Array.Empty<CardKeyword>(), new[] { ("AimPower", 4m) });
        CheckCard<Nock>(cs, Nock.CardId, 0, CardType.Skill, CardRarity.Common, false, Array.Empty<CardKeyword>(), new[] { ("AimPower", 5m) });
        CheckCard<Brace>(cs, Brace.CardId, 0, CardType.Skill, CardRarity.Uncommon, true, Array.Empty<CardKeyword>(), new[] { ("AimPower", 8m) });
        CheckCard<ShowOff>(cs, ShowOff.CardId, 1, CardType.Skill, CardRarity.Rare, false, new[] { CardKeyword.Exhaust },
            new[] { ("BaseAim", 5m), ("AimPower", 5m), ("ShowOffPower", 2m) });
        CheckCard<Yah>(cs, Yah.CardId, 1, CardType.Power, CardRarity.Rare, false, Array.Empty<CardKeyword>(), new[] { ("Energy", 1m) });
        CheckCard<Quiver>(cs, Quiver.CardId, 1, CardType.Power, CardRarity.Rare, false, Array.Empty<CardKeyword>(), new[] { ("Repeat", 1m) });
        CheckCard<ExplosiveArrows>(cs, ExplosiveArrows.CardId, 1, CardType.Power, CardRarity.Rare, false, Array.Empty<CardKeyword>(), new[] { ("ExplosiveArrowsPower", 6m) });
        CheckCard<Honing>(cs, Honing.CardId, 3, CardType.Power, CardRarity.Rare, false, Array.Empty<CardKeyword>(), new[] { ("HoningPower", 50m) });
        CheckCard<SerratedArrows>(cs, SerratedArrows.CardId, 1, CardType.Power, CardRarity.Uncommon, false, Array.Empty<CardKeyword>(), new[] { ("SerratedArrowsPower", 25m) });
        var showOff = cs.CreateCard(ShowOff.CardId, cs.Player);
        Assert.True(showOff.Vars["BaseAim"] is IntVar, "ShowOff.cs:159 IntVar");
        Assert.True(showOff.Vars["AimPower"] is PowerVar<AimPower>);
        Assert.True(cs.CreateCard(Yah.CardId, cs.Player).Vars["Energy"] is EnergyVar);
        Assert.True(cs.CreateCard(Quiver.CardId, cs.Player).Vars["Repeat"] is RepeatVar, "Quiver.cs:85 RepeatVar (the game's own Repeat)");
    }

    public static void Test_V0113FoolC3_PowerRegistration()
    {
        CheckPower<ArcheryPower>(ArcheryPower.PowerId, PowerInstanceType.None);
        CheckPower<ShowOffPower>(ShowOffPower.PowerId, PowerInstanceType.Instanced);
        CheckPower<YahPower>(YahPower.PowerId, PowerInstanceType.None);
        CheckPower<ExplosiveArrowsPower>(ExplosiveArrowsPower.PowerId, PowerInstanceType.None);
        CheckPower<HoningPower>(HoningPower.PowerId, PowerInstanceType.None);
        CheckPower<SerratedArrowsPower>(SerratedArrowsPower.PowerId, PowerInstanceType.None);
    }

    public static void Test_V0113FoolC3_RelicAndPotionRegistration()
    {
        CheckRelic<SongBow>(SongBow.RelicId, RelicRarity.Starter, new[] { ("AimPower", 6m) });
        CheckRelic<Storyteller>(Storyteller.RelicId, RelicRarity.Starter, new[] { ("AimPower", 12m), ("EndOfTurnAim", 3m) });
        CheckRelic<WhittlingKnife>(WhittlingKnife.RelicId, RelicRarity.Uncommon, new[] { ("AimPower", 5m) });
        CheckRelic<Twine>(Twine.RelicId, RelicRarity.Rare, new[] { ("Block", 4m) });
        var twine = RelicRegistry.Create(Twine.RelicId);
        Assert.Equal(ValueProp.Unpowered, ((BlockVar)twine.DynamicVars["Block"]).Props, "Twine.cs:98 BlockVar(4, Unpowered)");

        var potion = PotionRegistry.Create(PrecisionPotion.PotionId);
        Assert.True(potion is PrecisionPotion);
        Assert.Equal(PotionRarity.Common, potion.Rarity);
        Assert.Equal(PotionUsage.CombatOnly, potion.Usage);
        Assert.Equal(TargetType.AnyPlayer, potion.TargetType);
        Assert.SequenceEqual(new[] { "AimPower" }, potion.DynamicVars.All.Select(v => v.Name).ToArray());
        Assert.Equal(21m, potion.DynamicVars["AimPower"].BaseValue);
    }

    // ---------------------------------------------------------------- cards

    public static void Test_V0113FoolC3_NockGivesAimAndUpgradeAddsTwo()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlay(cs, Nock.CardId, null);
        var aim = cs.Player.GetPower<AimPower>()!;
        Assert.Equal(5, aim.Amount);
        Assert.Equal(cs.Player.CombatId, aim.ApplierId, "applier = the owner (Nock.cs:83)");
        var up = AddToHand(cs, Nock.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(7m, up.Vars["AimPower"].BaseValue, "upgrade +2 (Nock.cs:137)");
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(12, aim.Amount, "Aim stacks (Counter)");
    }

    public static void Test_V0113FoolC3_ArcheryGivesAimAtTheStartOfEachOwnTurn()
    {
        var cs = NewCombat();
        AddMonster(cs);
        AutoPlay(cs, Archery.CardId, null);
        var archery = cs.Player.GetPower<ArcheryPower>()!;
        Assert.Equal(4, archery.Amount, "ARCHERY_POWER, amount = the AimPower var (Archery.cs:81)");
        Assert.Null(cs.Player.GetPower<AimPower>(), "no Aim when played");
        Hook.AfterSideTurnStart(cs, CombatSide.Enemy, cs.Monsters.Cast<CreatureState>().ToList());
        Assert.Null(cs.Player.GetPower<AimPower>(), "the enemy side's turn start does nothing (ArcheryPower.cs:54)");
        Hook.AfterSideTurnStart(cs, CombatSide.Player, cs.Allies);
        Assert.Equal(4, cs.Player.GetPower<AimPower>()!.Amount);
        Hook.AfterSideTurnStart(cs, CombatSide.Player, cs.Allies);
        Assert.Equal(8, cs.Player.GetPower<AimPower>()!.Amount, "every own turn start");
        var up = AddToHand(cs, Archery.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(5m, up.Vars["AimPower"].BaseValue, "upgrade +1 (Archery.cs:135)");
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(9, archery.Amount, "ARCHERY_POWER stacks");
    }

    public static void Test_V0113FoolC3_BraceAppliesAimOncePerEnergyOfX()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var brace = AddToHand(cs, Brace.CardId);
        Assert.True(brace.EnergyCost.CostsX, "X cost (Brace.cs:123)");
        cs.Player.Energy = 3;
        CardCmd.AutoPlay(cs, brace, null);
        Assert.Equal(24, cs.Player.GetPower<AimPower>()!.Amount, "X = 3: three applications of 8");
        Assert.Equal(3, cs.History.Entries<PowerReceivedEntry>().Count(e => e.PowerId == AimPower.PowerId), "three separate applications (Brace.cs:95 in a loop)");

        var cs2 = NewCombat();
        AddMonster(cs2);
        cs2.Player.Energy = 0;
        AutoPlay(cs2, Brace.CardId, null);
        Assert.Null(cs2.Player.GetPower<AimPower>(), "X = 0: nothing");

        var cs3 = NewCombat();
        AddMonster(cs3);
        var up = AddToHand(cs3, Brace.CardId);
        CardCmd.Upgrade(cs3, up);
        Assert.Equal(11m, up.Vars["AimPower"].BaseValue, "upgrade +3 (Brace.cs:150)");
        cs3.Player.Energy = 2;
        CardCmd.AutoPlay(cs3, up, null);
        Assert.Equal(22, cs3.Player.GetPower<AimPower>()!.Amount);
    }

    public static void Test_V0113FoolC3_YahGivesEnergyOnTheFirstDislodgeOfYourArrowEachTurn()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, Yah.CardId, null);
        var yah = cs.Player.GetPower<YahPower>()!;
        Assert.Equal(1, yah.Amount, "amount = Energy var (Yah.cs:81)");
        AutoPlay(cs, FoolishShot.CardId, m);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(2, m.GetPower<ImpaledPower>()!.ArrowCount);
        cs.Player.Energy = 0;
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(1, cs.Player.Energy, "first dislodge this turn: +1");
        Assert.True(yah.TriggeredThisTurn);
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(1, cs.Player.Energy, "second dislodge the same turn: nothing (YahPower.cs:60-67)");

        // the enemy side's turn start does not reset; the owner's does
        Hook.BeforeSideTurnStart(cs, CombatSide.Enemy, cs.Monsters.Cast<CreatureState>().ToList());
        Assert.True(yah.TriggeredThisTurn);
        Hook.BeforeSideTurnStart(cs, CombatSide.Player, cs.Allies);
        Assert.False(yah.TriggeredThisTurn, "reset at the owner's BeforeSideTurnStart (YahPower.cs:125-131)");
        AutoPlay(cs, FoolishShot.CardId, m);
        // the 3-hit counter path dislodges too
        var impaled = m.GetPower<ImpaledPower>()!;
        AutoPlay(cs, StrikeIronclad.CardId, m);
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(1, cs.Player.Energy);
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(0, impaled.ArrowCount);
        Assert.Equal(2, cs.Player.Energy, "a new turn: the counter dislodge gives +1 again");

        var up = AddToHand(cs, Yah.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(2m, up.Vars.Energy.BaseValue, "upgrade +1 (Yah.cs:135)");
    }

    public static void Test_V0113FoolC3_YahIgnoresADestroyedArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        PowerCmd.Apply<YahPower>(cs, cs.Player, 1m, cs.Player, null);
        AutoPlay(cs, FoolishShot.CardId, m);
        cs.Player.Arrows[0].DestroyAfterImpaled = true;
        cs.Player.Energy = 0;
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(0, cs.Player.Energy, "a destroyed arrow fires no AfterArrowDislodged");
        Assert.False(cs.Player.GetPower<YahPower>()!.TriggeredThisTurn);
    }

    public static void Test_V0113FoolC3_QuiverAddsSlotsThatShootAtOnce()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        Assert.Equal(0, cs.Player.Arrows.Count);
        AutoPlay(cs, Quiver.CardId, null);
        Assert.Equal(1, cs.Player.Arrows.Count, "Repeat 1 (Quiver.cs:61-64)");
        Assert.Equal(1, cs.Player.AvailableArrowCount, "available at once");
        var up = AddToHand(cs, Quiver.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(2m, up.Vars.Repeat.BaseValue, "upgrade +1 (Quiver.cs:107)");
        CardCmd.AutoPlay(cs, up, null);
        Assert.Equal(3, cs.Player.AvailableArrowCount);
        for (int i = 0; i < 3; i++)
        {
            AutoPlay(cs, FoolishShot.CardId, m);
        }
        Assert.Equal(300 - 45, m.CurrentHp, "three arrows, three shots");
        Assert.Equal(3, m.GetPower<ImpaledPower>()!.ArrowCount);
        Assert.Equal(3, cs.Player.Arrows.Count, "no Shoot-rule slot: the player already had slots");
    }

    public static void Test_V0113FoolC3_ExplosiveArrowsDamagesAllHittableEnemiesWhenYourArrowImpales()
    {
        var cs = NewCombat();
        var m1 = AddMonster(cs, 100);
        var m2 = AddMonster(cs, 100);
        var dead = AddMonster(cs, 100);
        dead.CurrentHp = 0;
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, ExplosiveArrows.CardId, null);
        Assert.Equal(6, cs.Player.GetPower<ExplosiveArrowsPower>()!.Amount);
        PowerCmd.Apply<StrengthPower>(cs, cs.Player, 5m, cs.Player, null);
        AutoPlay(cs, FoolishShot.CardId, m1);
        Assert.Equal(100 - (15 + 5) - 6, m1.CurrentHp, "the shot (powered, +Strength), then 6 unpowered (Strength not added)");
        Assert.Equal(100 - 6, m2.CurrentHp, "every hittable enemy");
        Assert.Equal(0, dead.CurrentHp);
        var impaled = m1.GetPower<ImpaledPower>()!;
        Assert.Equal(ImpaledPower.HitCounterStart, impaled.HitCounter, "the explosion is unpowered, so the 3-hit counter does not move");

        // no arrow available: no impale, no explosion
        AutoPlay(cs, FoolishShot.CardId, m2);
        Assert.Equal(94, m2.CurrentHp);
        var up = AddToHand(cs, ExplosiveArrows.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(8m, up.Vars["ExplosiveArrowsPower"].BaseValue, "upgrade +2 (ExplosiveArrows.cs:109)");
    }

    public static void Test_V0113FoolC3_HoningMultipliesOnlyYourPoweredArrowDamage()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, Honing.CardId, null);
        var honing = cs.Player.GetPower<HoningPower>()!;
        Assert.Equal(50, honing.Amount);
        var shot = AddToHand(cs, FoolishShot.CardId);
        CardCmd.Upgrade(cs, shot);
        CardCmd.AutoPlay(cs, shot, m);
        Assert.Equal(300 - 30, m.CurrentHp, "20 x 1.5 on FromArrow damage");
        AutoPlay(cs, StrikeIronclad.CardId, m);
        Assert.Equal(270 - 6, m.CurrentHp, "a non-arrow attack is not multiplied");
        Assert.Equal(1m, honing.ModifyDamageMultiplicative(cs.Run, m, 10m, ValueProp.Unpowered | ValueProp.FromArrow, cs.Player, null, null), "unpowered: x1");
        Assert.Equal(1m, honing.ModifyDamageMultiplicative(cs.Run, cs.Player, 10m, ValueProp.Move | ValueProp.FromArrow, m, null, null), "another dealer: x1");
        Assert.Equal(1.5m, honing.ModifyDamageMultiplicative(cs.Run, m, 10m, ValueProp.Move | ValueProp.FromArrow, cs.Player, null, null));
        var up = AddToHand(cs, Honing.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(2, up.EnergyCost.GetWithModifiers(cs, up, CostModifiers.All), "upgrade: cost 3 -> 2 (Honing.cs:135)");
        Assert.Equal(50m, up.Vars["HoningPower"].BaseValue, "the var does not change");
    }

    public static void Test_V0113FoolC3_SerratedArrowsMultipliesPoweredDamageToImpaledTargets()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        var other = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, SerratedArrows.CardId, null);
        var serrated = cs.Player.GetPower<SerratedArrowsPower>()!;
        Assert.Equal(25, serrated.Amount);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(300 - 15, m.CurrentHp, "the target is impaled only after the shot's hits");
        AutoPlay(cs, Bash.CardId, m);
        Assert.Equal(285 - 10, m.CurrentHp, "8 x 1.25 against an impaled target (no FromArrow needed)");
        AutoPlay(cs, Bash.CardId, other);
        Assert.Equal(300 - 8, other.CurrentHp, "not impaled: x1");
        Assert.Equal(1m, serrated.ModifyDamageMultiplicative(cs.Run, m, 10m, ValueProp.Unpowered, cs.Player, null, null), "unpowered: x1");
        Assert.Equal(1m, serrated.ModifyDamageMultiplicative(cs.Run, m, 10m, ValueProp.Move, other, null, null), "an enemy dealer: x1");

        // the owner's pets count as dealers (SerratedArrowsPower.cs:25)
        var pet = new MonsterState(cs.AllocateCreatureId(), DummyDef, CombatSide.Player, 10, 10, null, null);
        cs.Player.AddPetInternal(pet);
        Assert.Equal(1.25m, serrated.ModifyDamageMultiplicative(cs.Run, m, 10m, ValueProp.Move, pet, null, null), "a pet of the owner");
        var up = AddToHand(cs, SerratedArrows.CardId);
        CardCmd.Upgrade(cs, up);
        Assert.Equal(50m, up.Vars["SerratedArrowsPower"].BaseValue, "upgrade +25 (SerratedArrows.cs:135)");
    }

    public static void Test_V0113FoolC3_ShowOffKillGrowsTheCardAndItsDeckVersion()
    {
        var cs = NewCombat();
        var m1 = AddMonster(cs, 30);
        var m2 = AddMonster(cs, 30);
        var deckCard = cs.CreateCard(ShowOff.CardId, cs.Player);
        cs.Player.Deck.Add(deckCard);
        var card = deckCard.CloneForCombat(cs.AllocateCardInstanceId());
        cs.Player.Hand.AddInternal(card);

        CardCmd.AutoPlay(cs, card, null);
        Assert.Equal(5, cs.Player.GetPower<AimPower>()!.Amount, "Aim = CurrentAim (5)");
        var power = cs.Player.GetPower<ShowOffPower>()!;
        Assert.Equal(2, power.Amount);
        Assert.Equal(card.InstanceId, power.ShowOffInstanceId, "ShowOffInstance = this card (ShowOff.cs OnPlay)");
        Assert.True(cs.Player.ExhaustPile.Contains(card), "Exhaust");

        CreatureCmd.Damage(cs, m1, 100m, ValueProp.Unpowered, (CreatureState?)null);
        Assert.True(m1.IsDead);
        Assert.Equal(2, ShowOff.GetIncreasedAim(card));
        Assert.Equal(7, ShowOff.GetCurrentAim(card), "CurrentAim = BaseAim + IncreasedAim");
        Assert.Equal(7m, card.Vars["AimPower"].BaseValue, "the CurrentAim setter writes the AimPower var");
        Assert.Equal(2, ShowOff.GetIncreasedAim(deckCard), "the deck version grows too (ShowOff.cs:193)");
        Assert.Equal(7m, deckCard.Vars["AimPower"].BaseValue);
        Assert.Null(cs.Player.GetPower<ShowOffPower>(), "removed after its kill");

        CreatureCmd.Damage(cs, m2, 100m, ValueProp.Unpowered, (CreatureState?)null);
        Assert.Equal(2, ShowOff.GetIncreasedAim(deckCard), "no power, no more growth");

        // upgrade keeps the growth: ShowOffPower +1, AimPower = 5 + IncreasedAim
        CardCmd.Upgrade(null, deckCard); // both monsters are dead, so the combat is ending: upgrade outside combat
        Assert.Equal(3m, deckCard.Vars["ShowOffPower"].BaseValue);
        Assert.Equal(7m, deckCard.Vars["AimPower"].BaseValue);
        Assert.Equal(7, ShowOff.GetCurrentAim(deckCard));
    }

    public static void Test_V0113FoolC3_ShowOffPowerIgnoresMinionsAndEndsWithTheTurn()
    {
        var cs = NewCombat();
        var minion = AddMonster(cs, 10);
        AddMonster(cs, 30);
        PowerCmd.Apply<MinionPower>(cs, minion, 1m, minion, null);
        var card = AddToHand(cs, ShowOff.CardId);
        CardCmd.AutoPlay(cs, card, null);
        CreatureCmd.Damage(cs, minion, 100m, ValueProp.Unpowered, (CreatureState?)null);
        Assert.True(minion.IsDead);
        Assert.Equal(0, ShowOff.GetIncreasedAim(card), "a death that does not trigger fatal (MINION) does not count");
        Assert.NotNull(cs.Player.GetPower<ShowOffPower>());
        Hook.AfterSideTurnEnd(cs, CombatSide.Enemy, cs.Monsters.Cast<CreatureState>().ToList());
        Assert.NotNull(cs.Player.GetPower<ShowOffPower>(), "the enemy side's turn end does not remove it");
        Hook.AfterSideTurnEnd(cs, CombatSide.Player, cs.Allies);
        Assert.Null(cs.Player.GetPower<ShowOffPower>(), "removed at the owner's AfterSideTurnEnd (ShowOffPower.cs:125)");
        Assert.Equal(0, ShowOff.GetIncreasedAim(card));
    }

    public static void Test_V0113FoolC3_ShowOffPowersAreInstancedPerPlay()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 30);
        AddMonster(cs, 30);
        var a = AddToHand(cs, ShowOff.CardId);
        var b = AddToHand(cs, ShowOff.CardId);
        CardCmd.Upgrade(cs, b);
        CardCmd.AutoPlay(cs, a, null);
        CardCmd.AutoPlay(cs, b, null);
        Assert.Equal(2, cs.Player.Powers.Count(p => p is ShowOffPower), "Instanced: one per play");
        Assert.Equal(10, cs.Player.GetPower<AimPower>()!.Amount);
        CreatureCmd.Damage(cs, m, 100m, ValueProp.Unpowered, (CreatureState?)null);
        Assert.Equal(2, ShowOff.GetIncreasedAim(a));
        Assert.Equal(3, ShowOff.GetIncreasedAim(b), "each power grows its own card by its own amount (upgraded: 3)");
        Assert.Equal(0, cs.Player.Powers.Count(p => p is ShowOffPower));
    }

    public static void Test_V0113FoolC3_ShowOffDowngradeAndCloneKeepTheGrowth()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = AddToHand(cs, ShowOff.CardId);
        ShowOff.IncreaseAim(card, 4);
        CardCmd.Upgrade(cs, card);
        Assert.Equal(9m, card.Vars["AimPower"].BaseValue);
        var clone = cs.DeepClone();
        Assert.Equal(StateHasher.Hash(cs), StateHasher.Hash(clone));
        var cloneCard = clone.Player.Hand.Cards.First(c => c.Id == ShowOff.CardId);
        ShowOff.IncreaseAim(cloneCard, 1);
        Assert.Equal(4, ShowOff.GetIncreasedAim(card), "the clone's state is independent");
        Assert.NotEqual(StateHasher.Hash(cs), StateHasher.Hash(clone), "IncreasedAim is hashed");
        CardCmd.Downgrade(cs, card);
        Assert.Equal(9m, card.Vars["AimPower"].BaseValue, "AfterDowngraded recomputes 5 + 4");
        Assert.Equal(2m, card.Vars["ShowOffPower"].BaseValue);
    }

    // ---------------------------------------------------------------- relics and potion

    public static void Test_V0113FoolC3_SongBowGivesAimOnEnteringACombatRoom()
    {
        var cs = NewCombat();
        AddMonster(cs);
        cs.Run.Combat = cs;
        RelicCmd.Obtain(cs.Run, new SongBow(), cs.Player);
        Hook.AfterRoomEntered(cs.Run, new TreasureRoom(0));
        Assert.Null(cs.Player.GetPower<AimPower>(), "not a combat room");
        Hook.AfterRoomEntered(cs.Run, CombatRoom());
        var aim = cs.Player.GetPower<AimPower>()!;
        Assert.Equal(6, aim.Amount);
        Assert.Equal(cs.Player.CombatId, aim.ApplierId);
    }

    public static void Test_V0113FoolC3_StorytellerGivesAimOnEntryAndAtEachOwnTurnEnd()
    {
        var cs = NewCombat();
        AddMonster(cs);
        cs.Run.Combat = cs;
        RelicCmd.Obtain(cs.Run, new Storyteller(), cs.Player);
        Hook.AfterRoomEntered(cs.Run, CombatRoom());
        Assert.Equal(12, cs.Player.GetPower<AimPower>()!.Amount);
        Hook.BeforeSideTurnEnd(cs, CombatSide.Enemy, cs.Monsters.Cast<CreatureState>().ToList());
        Assert.Equal(12, cs.Player.GetPower<AimPower>()!.Amount, "not on the enemy side's turn end");
        Hook.BeforeSideTurnEnd(cs, CombatSide.Player, cs.Allies);
        Assert.Equal(15, cs.Player.GetPower<AimPower>()!.Amount, "EndOfTurnAim 3 (Storyteller.cs:127-130)");
    }

    public static void Test_V0113FoolC3_TouchOfOrobasTurnsSongBowIntoStoryteller()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(7272UL), 0, null);
        RelicCmd.Obtain(rs, SongBow.RelicId, player);
        var touch = new TouchOfOrobas();
        Assert.True(touch.SetupForPlayer(rs, player));
        Assert.Equal(Storyteller.RelicId, touch.UpgradedRelic);
        RelicCmd.Obtain(rs, touch, player);
        Assert.True(player.Relics.Any(r => r is Storyteller), "the STORYTELLER def exists and replaces SONG_BOW");
        Assert.True(player.Relics.All(r => r.Id != SongBow.RelicId));
    }

    public static void Test_V0113FoolC3_WhittlingKnifeGivesAimOnYourShuffle()
    {
        var cs = NewCombat();
        AddMonster(cs);
        RelicCmd.Obtain(cs.Run, new WhittlingKnife(), cs.Player);
        cs.Player.DiscardPile.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        CardPileCmd.Shuffle(cs, cs.Player);
        Assert.Equal(5, cs.Player.GetPower<AimPower>()!.Amount);
        CardPileCmd.Shuffle(cs, cs.Player);
        Assert.Equal(10, cs.Player.GetPower<AimPower>()!.Amount, "every shuffle");
        Assert.Equal(cs.Player.CombatId, cs.Player.GetPower<AimPower>()!.ApplierId);
    }

    public static void Test_V0113FoolC3_TwineBlocksOnEveryDislodgeOfYourArrow()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        RelicCmd.Obtain(cs.Run, new Twine(), cs.Player);
        PowerCmd.Apply<DexterityPower>(cs, cs.Player, 3m, cs.Player, null);
        ArrowCmd.GainArrowSlot(cs.Player);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, FoolishShot.CardId, m);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(0, cs.Player.Block, "impaling gives nothing");
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(4, cs.Player.Block, "4, unpowered (Dexterity not added)");
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(8, cs.Player.Block, "no per-turn limit");

        // a destroyed arrow is never dislodged: no block
        AutoPlay(cs, FoolishShot.CardId, m);
        cs.Player.Arrows.First(a => a.Status == ArrowStatus.Away).DestroyAfterImpaled = true;
        ArrowCmd.DislodgeArrow(cs, m, cs.Player, null);
        Assert.Equal(8, cs.Player.Block);
    }

    public static void Test_V0113FoolC3_PrecisionPotionGivesTheTargetAim()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var potion = PotionRegistry.Create(PrecisionPotion.PotionId);
        potion.AttachTo(cs.Player);
        cs.Player.PotionSlots[0] = potion;
        potion.OnUseWrapper(cs.Run, cs.Player);
        var aim = cs.Player.GetPower<AimPower>()!;
        Assert.Equal(21, aim.Amount);
        Assert.Equal(cs.Player.CombatId, aim.ApplierId, "applier = the potion's owner (PrecisionPotion.cs:57)");
    }

    public static void Test_V0113FoolC3_AimFromC3SourcesFeedsTheNextArrowAttack()
    {
        var cs = NewCombat();
        var m = AddMonster(cs, 300);
        ArrowCmd.GainArrowSlot(cs.Player);
        AutoPlay(cs, Nock.CardId, null);
        AutoPlay(cs, Honing.CardId, null);
        AutoPlay(cs, FoolishShot.CardId, m);
        Assert.Equal(300 - 30, m.CurrentHp, "(15 + 5 Aim) x 1.5 Honing");
        Assert.Null(cs.Player.GetPower<AimPower>(), "Aim spent");
    }

    // ---------------------------------------------------------------- helpers

    private static void CheckCard<T>(CombatState cs, string id, int cost, CardType type, CardRarity rarity, bool costsX, CardKeyword[] keywords, (string Key, decimal Value)[] vars)
        where T : CardDef
    {
        var def = CardRegistry.Get(id);
        Assert.True(def is T, $"{id} def type");
        Assert.Equal(cost, def.CanonicalCost, $"{id} cost");
        Assert.Equal(type, def.Type, $"{id} type");
        Assert.Equal(rarity, def.Rarity, $"{id} rarity");
        Assert.Equal(TargetType.Self, def.TargetType, $"{id} target");
        Assert.Equal(costsX, def.CostsX, $"{id} X cost");
        Assert.SequenceEqual(keywords, def.CanonicalKeywords.ToArray(), $"{id} keywords");
        Assert.Equal(0, def.CanonicalTags.Count, $"{id} has no tags");
        var card = cs.CreateCard(def, cs.Player);
        Assert.SequenceEqual(vars.Select(v => v.Key).ToArray(), card.Vars.All.Select(v => v.Name).ToArray(), $"{id} var keys");
        foreach (var (key, value) in vars)
        {
            Assert.Equal(value, card.Vars[key].BaseValue, $"{id} {key}");
        }
    }

    private static void CheckPower<T>(string id, PowerInstanceType instanceType)
        where T : PowerModel
    {
        var power = PowerRegistry.Create(id);
        Assert.True(power is T, $"{id} type");
        Assert.Equal(PowerType.Buff, power.Type, $"{id} buff");
        Assert.Equal(PowerStackType.Counter, power.StackType, $"{id} counter");
        Assert.Equal(instanceType, power.InstanceType, $"{id} instance type");
    }

    private static void CheckRelic<T>(string id, RelicRarity rarity, (string Key, decimal Value)[] vars)
        where T : RelicModel
    {
        var relic = RelicRegistry.Create(id);
        Assert.True(relic is T, $"{id} type");
        Assert.Equal(rarity, relic.Rarity, $"{id} rarity");
        Assert.SequenceEqual(vars.Select(v => v.Key).ToArray(), relic.DynamicVars.All.Select(v => v.Name).ToArray(), $"{id} var keys");
        foreach (var (key, value) in vars)
        {
            Assert.Equal(value, relic.DynamicVars[key].BaseValue, $"{id} {key}");
        }
    }

    private static CombatRoom CombatRoom() => new(EncounterRegistry.Get(EncounterRegistry.AllIds[0]));

    private static CardInstance AddToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static void AutoPlay(CombatState cs, string cardId, CreatureState? target) => CardCmd.AutoPlay(cs, AddToHand(cs, cardId), target);

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        player.Energy = 3;
        var cs = new CombatState(player, "V0113_FOOL_C3", 0, new RunRngSet(new Rng(4243UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0113_FOOL_C3_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_FOOL_C3_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}

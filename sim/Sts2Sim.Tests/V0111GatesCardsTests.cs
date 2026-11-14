using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Cards.Enchantments;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// Group A of the v0.111.0 gates (cards, enchantments; docs/version-migration-playbook.md "Gating old rules"): the
// PRE-MIGRATION behaviour (commit 06a2c25) of every card / enchantment the first migration wave edited in place, with
// citations into the v0.111.0 decompile (output/server-bootstrap/linux-decompiled). The v0.113.0 expectations stay in
// Content_v0113_cardsTests, CardKernelTests and V0111GatesCardsDefaultTests below.
[RulesVersion("0.111.0")]
public static class V0111GatesCardsTests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    public static void Test_V0111GatesCards_ValuesFollowTheOldDecompile()
    {
        var salvo = new CardInstance(CardRegistry.Get(Salvo.CardId), 1);
        Assert.Equal(12m, salvo.Vars.Damage.BaseValue, "v0.111.0 Salvo.cs:120 damage 12");
        salvo.Upgrade();
        Assert.Equal(16m, salvo.Vars.Damage.BaseValue, "upgrade +4 (unchanged)");

        var diveBomb = new CardInstance(CardRegistry.Get(MinionDiveBomb.CardId), 2);
        Assert.Equal(13m, diveBomb.Vars.Damage.BaseValue, "v0.111.0 MinionDiveBomb.cs:119 damage 13");
        diveBomb.Upgrade();
        Assert.Equal(16m, diveBomb.Vars.Damage.BaseValue, "v0.111.0 MinionDiveBomb.cs:145 upgrade +3");

        var enlightenment = new CardInstance(CardRegistry.Get(Enlightenment.CardId), 3);
        Assert.True(enlightenment.Def is EnlightenmentV0111, "the frozen v0.111.0 copy");
        Assert.True(enlightenment.HasKeyword(CardKeyword.Exhaust), "v0.111.0 Enlightenment.cs:12 CanonicalKeywords { Exhaust }");

        var dowsing = new CardInstance(CardRegistry.Get(Dowsing.CardId), 4);
        Assert.True(dowsing.Def is DowsingV0111, "the frozen v0.111.0 copy");
        Assert.Equal(5m, dowsing.Vars[Dowsing.RoomsKey].BaseValue, "v0.111.0 Dowsing.cs:104 Rooms 5");
        Assert.Equal(5, DowsingV0111.MaxRooms, "v0.111.0 Dowsing.cs:96 maxRooms 5");

        var expectAFight = new CardInstance(CardRegistry.Get(ExpectAFight.CardId), 5);
        Assert.True(expectAFight.Def is ExpectAFightV0111, "the frozen v0.111.0 copy");
        Assert.Equal(15m, expectAFight.Vars.CalculationBase.BaseValue, "v0.111.0 ExpectAFight.cs CalculationBase 15");
        Assert.Equal(5m, expectAFight.Vars.CalculationExtra.BaseValue, "CalculationExtra 5");
        expectAFight.Upgrade();
        Assert.Equal(16m, expectAFight.Vars.CalculationBase.BaseValue, "upgrade +1");
        Assert.Equal(8m, expectAFight.Vars.CalculationExtra.BaseValue, "upgrade +3");
    }

    public static void Test_V0111GatesCards_ExpectAFightScalesWithStrengthAndDiscountsNothing()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var strike = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        cs.Player.Hand.AddInternal(strike);
        PowerCmd.Apply(cs, StrengthPower.PowerId, cs.Player, 2m, cs.Player, null);
        var expectAFight = cs.CreateCard(ExpectAFight.CardId, cs.Player);
        cs.Player.Hand.AddInternal(expectAFight); // CalculatedVar counts only for a card in combat
        expectAFight.OnPlay(cs, new CardPlay(cs, expectAFight, null));
        Assert.Equal(25, cs.Player.Block, "15 + 5 x 2 Strength");
        Assert.Equal(1, strike.EnergyCost.GetWithModifiers(cs, strike, CostModifiers.All), "no cost reduction before v0.113.0");
    }

    public static void Test_V0111GatesCards_ExpertiseGivesTheDrawnCardsSingleTurnRetain()
    {
        var cs = NewCombat();
        AddMonster(cs);
        for (int i = 0; i < 4; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        var expertise = cs.CreateCard(Expertise.CardId, cs.Player);
        expertise.OnPlay(cs, new CardPlay(cs, expertise, null));
        Assert.Equal(2, cs.Player.Hand.Count, "draws Cards 2");
        Assert.True(cs.Player.Hand.Cards.All(c => c.HasSingleTurnRetain), "v0.111.0 Expertise.cs: ApplySingleTurnRetain on each drawn card");
        Assert.True(cs.Player.GetPower(Expertise.RetainHandPowerId) is null, "no RETAIN_HAND_POWER before v0.113.0");
    }

    public static void Test_V0111GatesCards_ForgottenRitualGainsEnergyUnconditionally()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var ritual = cs.CreateCard(ForgottenRitual.CardId, cs.Player);
        ritual.OnPlay(cs, new CardPlay(cs, ritual, null));
        Assert.Equal(6, cs.Player.Energy, "v0.111.0 ForgottenRitual.cs: 3 energy with no exhaust this turn");
    }

    public static void Test_V0111GatesCards_HelixDrillSubtractsItsModifiedCostInThePlayPile()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var drill = cs.CreateCard(HelixDrill.CardId, cs.Player);
        cs.Player.GetPile(PileType.Play).AddInternal(drill);
        drill.EnergyCost.SetThisCombat(2);
        cs.History.AppendEnergySpent(cs, 3, cs.Player);
        // v0.111.0 Models.Cards/HelixDrill.cs:109-112: in the Play pile, minus GetWithModifiers(All) = 2 (no play started:
        // the v0.113.0 rule would subtract nothing and give 3)
        Assert.Equal(1m, HelixDrill.EnergySpentThisTurn(cs, drill, null));
    }

    public static void Test_V0111GatesCards_ByrdonisEggsEachAddAHatchOption()
    {
        var rs = NewRun(11UL);
        Assert.False(rs.IsV0113, "a v0.111.0 run");
        var player = rs.Players[0];
        var options = new List<RestSiteOption>();
        for (int i = 0; i < 2; i++)
        {
            var egg = new CardInstance(CardRegistry.Get(ByrdonisEgg.CardId), rs.AllocateCardInstanceId());
            egg.AttachTo(player);
            player.Deck.Add(egg);
            var listener = egg.Def.CreateListener(egg)!;
            Assert.True(listener.TryModifyRestSiteOptions(rs, player, options), "v0.111.0 ByrdonisEgg.cs:20-27: every egg adds Hatch");
        }
        Assert.Equal(2, options.Count(o => o is HatchRestSiteOption), "two eggs, two Hatch options");
    }

    // Restored from 06a2c25 CardKernelTests.Test_CardKernel_EnchantedReplayCountReadsTheEnchantment (the first wave rewrote it).
    public static void Test_V0111GatesCards_GlamUsedThisCombat()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var card = MakeIn(cs, PileType.Hand, StrikeIronclad.CardId);
        Assert.Equal(0, card.GetEnchantedReplayCount());
        card.BaseReplayCount = 2;
        Assert.Equal(2, card.GetEnchantedReplayCount());
        var glam = (Glam)Assert.NotNull(CardCmd.Enchant(new Glam(), card, 1m));
        Assert.Equal(3, card.GetEnchantedReplayCount(), "Glam adds Times plays until it is used");
        var play = new CardPlay(cs, card, null);
        glam.AfterCardPlayed(cs, new CardPlay(cs, MakeIn(cs, PileType.Hand, DefendIronclad.CardId), null));
        Assert.False(glam.UsedThisCombat, "another card's play does not use Glam");
        glam.AfterCardPlayed(cs, play);
        Assert.True(glam.UsedThisCombat);
        Assert.Equal(EnchantmentStatus.Disabled, glam.Status);
        Assert.Equal(2, card.GetEnchantedReplayCount());
        // v0.111.0 Glam.cs:34-41: the flag, not the status, gates the extra play
        glam.Status = EnchantmentStatus.Normal;
        Assert.Equal(2, card.GetEnchantedReplayCount(), "UsedThisCombat still blocks the replay");
    }

    public static void Test_V0111GatesCards_GlamWritesItsFlagIntoTheCanonicalState()
    {
        var cs = NewCombat();
        var card = MakeIn(cs, PileType.Hand, StrikeIronclad.CardId);
        var glam = (Glam)Assert.NotNull(CardCmd.Enchant(new Glam(), card, 1m));
        var before = CanonicalBytes(glam);
        glam.AfterCardPlayed(cs, new CardPlay(cs, card, null));
        glam.Status = EnchantmentStatus.Normal;
        var after = CanonicalBytes(glam);
        Assert.Equal(before.Length, after.Length, "one bool, same layout");
        Assert.False(before.SequenceEqual(after), "v0.111.0 layout: _usedThisCombat after the vars");
    }

    public static void Test_V0111GatesCards_SownAndSwiftDisableOnPlay()
    {
        var cs = NewCombat(energy: 0);
        AddMonster(cs);
        var card = MakeIn(cs, PileType.Hand, StrikeIronclad.CardId);
        var sown = Assert.NotNull(CardCmd.Enchant(SownV0111Id, card, 1m));
        Assert.True(sown is SownV0111, "the frozen v0.111.0 copy (by id)");
        var play = new CardPlay(cs, card, null);
        sown.OnPlay(cs, play);
        Assert.Equal(EnchantmentStatus.Disabled, sown.Status, "v0.111.0 Sown.cs: OnPlay disables before gaining energy");
        sown.OnPlay(cs, play);
        Assert.Equal(1, cs.Player.Energy, "a replay of the same CardPlay gains nothing");

        for (int i = 0; i < 3; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        var other = MakeIn(cs, PileType.Hand, DefendIronclad.CardId);
        var swift = Assert.NotNull(CardCmd.Enchant<Swift>(other, 1m));
        Assert.True(swift is SwiftV0111, "Enchant<Swift> resolves the frozen copy (WingCharm, BeautifulBracelet)");
        int hand = cs.Player.Hand.Count;
        swift.OnPlay(cs, new CardPlay(cs, other, null));
        Assert.Equal(EnchantmentStatus.Disabled, swift.Status, "v0.111.0 Swift.cs: OnPlay disables before drawing");
        Assert.Equal(hand + 1, cs.Player.Hand.Count, "draws Amount 1");
    }

    public static void Test_V0111GatesCards_TezcatarasEmberCarriesADamageVar()
    {
        var ember = EnchantmentRegistry.Create(TezcatarasEmber.EnchantmentId);
        Assert.True(ember.DynamicVars[TezcatarasEmber.DamageKey] is DamageVar, "v0.111.0 TezcatarasEmber.cs:13 DamageVar(3, Move)");
        Assert.Equal(3m, ember.DynamicVars.Damage.BaseValue);
        Assert.Equal(3m, ember.EnchantDamageAdditive(6m, ValueProp.Move));
    }

    private const string SownV0111Id = "SOWN";

    private static byte[] CanonicalBytes(EnchantmentModel e)
    {
        var w = new CanonicalWriter();
        e.WriteCanonical(w);
        return w.ToArray();
    }

    private static RunState NewRun(ulong seed)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 60, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(seed), 0);
        player.PlayerRng = new PlayerRngSet(seed + 1);
        player.PlayerOdds = new PlayerOddsSet(player.PlayerRng, 0);
        return rs;
    }

    private static CombatState NewCombat(int energy = 3)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 70, 70, 3);
        player.Energy = energy;
        var cs = new CombatState(player, "V0111_GATES_A", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static CardInstance MakeIn(CombatState cs, PileType pile, string id)
    {
        var card = cs.CreateCard(CardRegistry.Get(id), cs.Player);
        cs.Player.GetPile(pile).AddInternal(card);
        return card;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0111_GATES_A_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("V0111_GATES_A_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}

// The current (v0.113.0) side of the group-A gates where no Content_v0113 test pins it, and the registry checks.
public static class V0111GatesCardsDefaultTests
{
    public static void Test_V0111GatesCardsDefault_CurrentRulesKeepTheCurrentModels()
    {
        Assert.True(CardRegistry.Get(Dowsing.CardId) is Dowsing);
        Assert.True(CardRegistry.Get(Enlightenment.CardId) is Enlightenment);
        Assert.True(CardRegistry.Get(ExpectAFight.CardId) is ExpectAFight);
        Assert.True(EnchantmentRegistry.Create(Sown.EnchantmentId) is Sown);
        Assert.True(EnchantmentRegistry.Create(Swift.EnchantmentId) is Swift);
        var card = new CardInstance(CardRegistry.Get(StrikeIronclad.CardId), 1);
        Assert.True(CardCmd.Enchant<Swift>(card, 1m) is Swift, "Enchant<T> under current rules: T itself");
        var ember = EnchantmentRegistry.Create(TezcatarasEmber.EnchantmentId);
        Assert.False(ember.DynamicVars[TezcatarasEmber.DamageKey] is DamageVar, "v0.113.0 TezcatarasEmber.cs:15 plain DynamicVar");
        Assert.Equal(10m, new CardInstance(CardRegistry.Get(Salvo.CardId), 2).Vars.Damage.BaseValue);
        int enchantments = EnchantmentRegistry.Count;
        int cards = CardRegistry.AllIds.Count;
        using (GameVersions.Use(GameVersions.V0111))
        {
            Assert.True(CardRegistry.Get(Dowsing.CardId) is DowsingV0111);
            Assert.True(EnchantmentRegistry.Create(Sown.EnchantmentId) is SownV0111);
            Assert.Equal(enchantments, EnchantmentRegistry.Count, "copies add no id");
            Assert.Equal(cards, CardRegistry.AllIds.Count, "copies add no id");
        }
    }

    public static void Test_V0111GatesCardsDefault_GlamWritesNoFlagUnderCurrentRules()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 70, 70, 3);
        var cs = new CombatState(player, "V0111_GATES_A_DEFAULT", 0, new RunRngSet(new Rng(1UL)));
        var card = cs.CreateCard(CardRegistry.Get(StrikeIronclad.CardId), cs.Player);
        cs.Player.Hand.AddInternal(card);
        var glam = (Glam)Assert.NotNull(CardCmd.Enchant(new Glam(), card, 1m));
        glam.AfterCardPlayed(cs, new CardPlay(cs, card, null));
        Assert.False(glam.UsedThisCombat, "the flag is v0.111.0-only");
        Assert.Equal(EnchantmentStatus.Disabled, glam.Status);
        Assert.Equal(0, card.GetEnchantedReplayCount(), "disabled: no extra play");
        glam.Status = EnchantmentStatus.Normal;
        Assert.Equal(1, card.GetEnchantedReplayCount(), "v0.113.0: Status is the only gate");
    }

    // SEEKER_STRIKE (no gate): 06a2c25 sorted the draw pile with List.Sort() (CardInstance.CompareTo through
    // Comparer<T>.Default), the migrated code with Sort(CardPileCmd.ShuffleOrder(cs)), which under v0.111.0 is
    // CompareForShuffle = the same v0.111.0 comparison. Sorting is unstable, so the two calls must also place EQUAL cards
    // (same id and upgrade level) in the same positions: this checks the permutations agree instance by instance.
    public static void Test_V0111GatesCardsDefault_DefaultSortAndShuffleOrderPermuteTiesAlike()
    {
        var ids = new[] { StrikeIronclad.CardId, DefendIronclad.CardId, "BASH", "SALVO", "SHIV" };
        var rng = new System.Random(20261114);
        int nextId = 1;
        for (int round = 0; round < 400; round++)
        {
            int n = rng.Next(0, 60);
            var cards = new List<CardInstance>(n);
            for (int i = 0; i < n; i++)
            {
                var card = new CardInstance(CardRegistry.Get(ids[rng.Next(ids.Length)]), nextId++);
                if (rng.Next(4) == 0 && card.IsUpgradable)
                {
                    card.Upgrade();
                }
                cards.Add(card);
            }
            var byDefault = new List<CardInstance>(cards);
            byDefault.Sort();
            var byComparison = new List<CardInstance>(cards);
            byComparison.Sort(CardPileCmd.CompareForShuffle);
            for (int i = 0; i < n; i++)
            {
                Assert.True(ReferenceEquals(byDefault[i], byComparison[i]), $"round {round}: position {i} differs");
            }
        }
    }
}

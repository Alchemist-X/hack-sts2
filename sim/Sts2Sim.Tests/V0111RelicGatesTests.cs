using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// Group B of "Gating old rules" (docs/version-migration-playbook.md): relics the first migration wave edited in place to
// v0.113.0. V0111RelicGatesTests pins the PRE-MIGRATION behaviour (commit 06a2c25) with citations into the v0.111.0 decompile
// (output/server-bootstrap/linux-decompiled/MegaCrit.Sts2.Core.Models.Relics); V0113RelicGateTwinTests pins the v0.113.0 side
// of the same observation, so each gate is checked in both directions.
[RulesVersion("0.111.0")]
public static class V0111RelicGatesTests
{
    public static void Test_V0111RelicGates_BrilliantScarfNeedsFiveCards()
    {
        Assert.Equal(5, new BrilliantScarf().DynamicVars.Cards.IntValue, "v0.111.0 BrilliantScarf.cs:34 CardsVar(5)");
    }

    public static void Test_V0111RelicGates_BingBongKeepsItsCloneInCardsToSkip()
    {
        var (rs, player) = RelicGateFixtures.NewRun();
        var bong = RelicGateFixtures.Equip(player, new BingBong());
        int emptyLength = RelicGateFixtures.CanonicalLength(bong);
        CardPileCmd.Add(rs, CardFactory.CreateRunCard(rs, CardRegistry.Get("BASH"), player), PileType.Deck);
        Assert.Equal(2, player.Deck.Count, "original plus one clone");
        // v0.111.0 BingBong.cs:57 CardsToSkip.Add(clone); the clone arrives with clonedBy = BingBong, so it is never removed
        Assert.Equal(emptyLength + 4, RelicGateFixtures.CanonicalLength(bong), "the clone id stays in the serialized set");
    }

    public static void Test_V0111RelicGates_BookRepairKnifeCountsEveryCreatureButTheOwner()
    {
        var cs = RelicGateFixtures.NewCombat();
        var knife = RelicGateFixtures.Equip(cs, new BookRepairKnife());
        cs.Player.CurrentHp = 50;
        var ally = RelicGateFixtures.AddMonster(cs, CombatSide.Player);
        knife.AfterDiedToDoom(cs, new CreatureState[] { ally });
        Assert.Equal(53, cs.Player.CurrentHp, "v0.111.0 BookRepairKnife.cs:26: a non-enemy creature counts too");
    }

    public static void Test_V0111RelicGates_JeweledMaskMakesThePowerFreeThisTurn()
    {
        var cs = RelicGateFixtures.NewCombat();
        RelicGateFixtures.AddCard(cs, cs.Player.DrawPile, RelicGateFixtures.Power);
        RelicGateFixtures.Equip(cs, new JeweledMask()).BeforeHandDraw(cs, cs.Player);
        var card = RelicGateFixtures.JeweledMaskPick(cs);
        Assert.True(card.EnergyCost.LocalModifiers.Any(m => m.Expiration != LocalCostModifierExpiration.EndOfCombat),
            "v0.111.0 JeweledMask.cs:67 SetToFreeThisTurn");
        Assert.False(card.EnergyCost.LocalModifiers.Any(m => m.Expiration == LocalCostModifierExpiration.EndOfCombat));
    }

    public static void Test_V0111RelicGates_KusarigamaKeepsTheCountAtCombatEnd()
    {
        var cs = RelicGateFixtures.NewCombat();
        var relic = RelicGateFixtures.KusarigamaAfterTwoAttacksAndCombatEnd(cs);
        Assert.Equal(2, relic.DisplayAmount, "v0.111.0 Kusarigama.cs:281-287: AfterCombatEnd does not reset AttacksPlayedThisTurn");
    }

    public static void Test_V0111RelicGates_VelvetChokerCountsAfterCardPlayed()
    {
        var cs = RelicGateFixtures.NewCombat();
        var choker = RelicGateFixtures.Equip(cs, new VelvetChoker());
        var card = RelicGateFixtures.AddCard(cs, cs.Player.Hand, RelicGateFixtures.Skill);
        for (int i = 0; i < 6; i++)
        {
            Assert.True(choker.ShouldPlay(cs, card, AutoPlayType.None), $"card {i + 1} may be played");
            choker.AfterCardPlayed(cs, new CardPlay(cs, card, null));
        }
        // v0.111.0 VelvetChoker.cs:44,66-69: the counter, not the combat history, blocks the seventh card
        Assert.False(choker.ShouldPlay(cs, card, AutoPlayType.None), "six plays counted by AfterCardPlayed");
        Assert.Equal(6, choker.DisplayAmount);
    }

    public static void Test_V0111RelicGates_RingingTriangleSkipsTheFirstFlush()
    {
        var cs = RelicGateFixtures.NewCombat();
        var triangle = RelicGateFixtures.Equip(cs, new RingingTriangle());
        cs.Player.TurnNumber = 1;
        Assert.False(triangle.ShouldFlush(cs, cs.Player), "v0.111.0 RingingTriangle.cs:15-22: no flush on turn 1");
        cs.Player.TurnNumber = 2;
        Assert.True(triangle.ShouldFlush(cs, cs.Player), "flush from turn 2");
    }

    public static void Test_V0111RelicGates_PowerCellShufflesAllZeroCostCardsOnce()
    {
        // v0.111.0 PowerCell.cs:59: one shuffle over every zero-cost card, so an Innate card can take the place of the
        // non-Innate one (v0.113.0 shuffles the non-Innate cards first and always takes them first).
        bool nonInnateLeftOut = false;
        for (ulong seed = 1; seed <= 40 && !nonInnateLeftOut; seed++)
        {
            nonInnateLeftOut = !RelicGateFixtures.PowerCellTakesTheNonInnate(seed);
        }
        Assert.True(nonInnateLeftOut, "some seed picks the two Innate cards");
    }

    public static void Test_V0111RelicGates_JossPaperDrawsThenResetsTheCounter()
    {
        var cs = RelicGateFixtures.NewCombat();
        var joss = RelicGateFixtures.JossPaperAfterFiveExhausts(cs);
        Assert.Equal(0, joss.CardsExhausted, "v0.111.0 JossPaper.cs:278,291");
        Assert.Equal(1, cs.Player.Hand.Cards.Count);
    }

    public static void Test_V0111RelicGates_LetterOpenerEndsCombatActiveOneSkillShort()
    {
        var cs = RelicGateFixtures.NewCombat();
        var opener = RelicGateFixtures.LetterOpenerAfterTwoSkillsAndCombatEnd(cs);
        // v0.111.0 LetterOpener.cs:285-286: Status = Normal, then IsActivating = false recomputes it from the count (2 of 3)
        Assert.Equal(RelicStatus.Active, opener.Status);
    }

    public static void Test_V0111RelicGates_OrderOnlyGatesKeepTheirEndState()
    {
        // BurningSticks (v0.111.0 :55-71), Permafrost (:57-71) and RainbowRing (:84-110) set their flag / count after the
        // effect on v0.111.0; the end state of an isolated trigger is the same on both versions.
        var cs = RelicGateFixtures.NewCombat();
        var permafrost = RelicGateFixtures.Equip(cs, new Permafrost());
        var power = RelicGateFixtures.AddCard(cs, cs.Player.Hand, RelicGateFixtures.Power);
        permafrost.AfterCardPlayed(cs, new CardPlay(cs, power, null));
        Assert.True(cs.Player.Block > 0, "Permafrost gave block");
        int block = cs.Player.Block;
        permafrost.AfterCardPlayed(cs, new CardPlay(cs, power, null));
        Assert.Equal(block, cs.Player.Block, "only once per combat");
    }
}

// The v0.113.0 side of the same observations (default rules).
public static class V0113RelicGateTwinTests
{
    public static void Test_V0113RelicGateTwin_BingBongWritesNoExtraState()
    {
        var (rs, player) = RelicGateFixtures.NewRun();
        var bong = RelicGateFixtures.Equip(player, new BingBong());
        int emptyLength = RelicGateFixtures.CanonicalLength(bong);
        CardPileCmd.Add(rs, CardFactory.CreateRunCard(rs, CardRegistry.Get("BASH"), player), PileType.Deck);
        Assert.Equal(2, player.Deck.Count, "original plus one clone");
        Assert.Equal(emptyLength, RelicGateFixtures.CanonicalLength(bong), "v0.113.0 BingBong.cs:52: no CardsToSkip");
    }

    public static void Test_V0113RelicGateTwin_BookRepairKnifeCountsEnemiesOnly()
    {
        var cs = RelicGateFixtures.NewCombat();
        var knife = RelicGateFixtures.Equip(cs, new BookRepairKnife());
        cs.Player.CurrentHp = 50;
        var ally = RelicGateFixtures.AddMonster(cs, CombatSide.Player);
        knife.AfterDiedToDoom(cs, new CreatureState[] { ally });
        Assert.Equal(50, cs.Player.CurrentHp, "v0.113.0 BookRepairKnife.cs:25: IsEnemy only");
    }

    public static void Test_V0113RelicGateTwin_JeweledMaskMakesThePowerFreeThisCombat()
    {
        var cs = RelicGateFixtures.NewCombat();
        RelicGateFixtures.AddCard(cs, cs.Player.DrawPile, RelicGateFixtures.Power);
        RelicGateFixtures.Equip(cs, new JeweledMask()).BeforeHandDraw(cs, cs.Player);
        var card = RelicGateFixtures.JeweledMaskPick(cs);
        Assert.True(card.EnergyCost.LocalModifiers.Any(m => m.Expiration == LocalCostModifierExpiration.EndOfCombat),
            "v0.113.0 JeweledMask.cs:67 SetToFreeThisCombat");
    }

    public static void Test_V0113RelicGateTwin_KusarigamaResetsAtCombatEnd()
    {
        var cs = RelicGateFixtures.NewCombat();
        var relic = RelicGateFixtures.KusarigamaAfterTwoAttacksAndCombatEnd(cs);
        Assert.Equal(0, relic.DisplayAmount, "v0.113.0 Kusarigama.cs:287");
    }

    public static void Test_V0113RelicGateTwin_VelvetChokerReadsTheHistory()
    {
        var cs = RelicGateFixtures.NewCombat();
        var choker = RelicGateFixtures.Equip(cs, new VelvetChoker());
        var card = RelicGateFixtures.AddCard(cs, cs.Player.Hand, RelicGateFixtures.Skill);
        for (int i = 0; i < 6; i++)
        {
            choker.AfterCardPlayed(cs, new CardPlay(cs, card, null));
        }
        Assert.True(choker.ShouldPlay(cs, card, AutoPlayType.None), "no CardPlayStarted entries: nothing counted");
    }

    public static void Test_V0113RelicGateTwin_RingingTriangleNeverBlocksTheFlush()
    {
        var cs = RelicGateFixtures.NewCombat();
        var triangle = RelicGateFixtures.Equip(cs, new RingingTriangle());
        cs.Player.TurnNumber = 1;
        Assert.True(triangle.ShouldFlush(cs, cs.Player), "v0.113.0 uses RetainHandPower instead");
    }

    public static void Test_V0113RelicGateTwin_PowerCellTakesNonInnateFirst()
    {
        for (ulong seed = 1; seed <= 40; seed++)
        {
            Assert.True(RelicGateFixtures.PowerCellTakesTheNonInnate(seed), $"seed {seed}: v0.113.0 PowerCell.cs:59-60");
        }
    }

    public static void Test_V0113RelicGateTwin_LetterOpenerEndsCombatNormal()
    {
        var cs = RelicGateFixtures.NewCombat();
        var opener = RelicGateFixtures.LetterOpenerAfterTwoSkillsAndCombatEnd(cs);
        Assert.Equal(RelicStatus.Normal, opener.Status, "v0.113.0 LetterOpener.cs:285-286 sets Status last");
    }

    public static void Test_V0113RelicGateTwin_JossPaperResetsThenDraws()
    {
        var cs = RelicGateFixtures.NewCombat();
        var joss = RelicGateFixtures.JossPaperAfterFiveExhausts(cs);
        Assert.Equal(0, joss.CardsExhausted);
        Assert.Equal(1, cs.Player.Hand.Cards.Count);
    }
}

internal static class RelicGateFixtures
{
    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("RELIC_GATES_TEST_MONSTER")
        {
        }

        public override int MinInitialHp(CombatState cs) => 50;

        public override int MaxInitialHp(CombatState cs) => 50;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    private sealed class CardDouble : CardDef
    {
        public CardDouble(string id, int cost, CardType type)
            : base(id, cost, type, CardRarity.Common, type == CardType.Attack ? TargetType.AnyEnemy : TargetType.Self)
        {
        }

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    public static readonly CardDef Skill = new CardDouble("RELIC_GATES_SKILL", 1, CardType.Skill);
    public static readonly CardDef Attack = new CardDouble("RELIC_GATES_ATTACK", 1, CardType.Attack);
    public static readonly CardDef Power = new CardDouble("RELIC_GATES_POWER", 1, CardType.Power);
    public static readonly CardDef ZeroCost = new CardDouble("RELIC_GATES_ZERO", 0, CardType.Skill);

    public static CombatState NewCombat(ulong seed = 4242UL)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        var run = RunState.CreateStandalone(player, new RunRngSet(seed), 0, null);
        var cs = new CombatState(run, player, "RELIC_GATES_TEST");
        cs.IsInProgress = true;
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble(), 50, 50, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    public static (RunState Rs, PlayerState Player) NewRun()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 60, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(4242UL), 0, null);
        return (rs, player);
    }

    public static MonsterState AddMonster(CombatState cs, CombatSide side)
    {
        var m = new MonsterState(cs.NextCreatureId++, new MonsterDouble(), 50, 50, null, null) { Side = side };
        return m;
    }

    public static T Equip<T>(CombatState cs, T relic) where T : RelicModel => Equip(cs.Player, relic);

    public static T Equip<T>(PlayerState player, T relic) where T : RelicModel
    {
        relic.AttachTo(player);
        player.Relics.Add(relic);
        return relic;
    }

    public static CardInstance AddCard(CombatState cs, CardPile pile, CardDef def)
    {
        var card = new CardInstance(def, cs.AllocateCardInstanceId());
        card.AttachTo(cs.Player);
        pile.AddInternal(card);
        return card;
    }

    public static int CanonicalLength(RelicModel relic)
    {
        var w = new CanonicalWriter();
        relic.WriteCanonical(w);
        return w.ToArray().Length;
    }

    public static CardInstance JeweledMaskPick(CombatState cs)
        => cs.Player.Hand.Cards.Single(c => c.Type == CardType.Power);

    public static Kusarigama KusarigamaAfterTwoAttacksAndCombatEnd(CombatState cs)
    {
        var relic = Equip(cs, new Kusarigama());
        var attack = AddCard(cs, cs.Player.Hand, Attack);
        relic.AfterCardPlayed(cs, new CardPlay(cs, attack, cs.Monsters[0]));
        relic.AfterCardPlayed(cs, new CardPlay(cs, attack, cs.Monsters[0]));
        relic.AfterCombatEnd(cs.Run, null);
        return relic;
    }

    public static LetterOpener LetterOpenerAfterTwoSkillsAndCombatEnd(CombatState cs)
    {
        var opener = Equip(cs, new LetterOpener());
        var skill = AddCard(cs, cs.Player.Hand, Skill);
        opener.AfterCardPlayed(cs, new CardPlay(cs, skill, null));
        opener.AfterCardPlayed(cs, new CardPlay(cs, skill, null));
        Assert.Equal(RelicStatus.Active, opener.Status, "one skill short of the trigger");
        opener.AfterCombatEnd(cs.Run, null);
        return opener;
    }

    public static bool PowerCellTakesTheNonInnate(ulong seed)
    {
        var cs = NewCombat(seed);
        var cell = Equip(cs, new PowerCell());
        var plain = AddCard(cs, cs.Player.DrawPile, ZeroCost);
        for (int i = 0; i < 2; i++)
        {
            AddCard(cs, cs.Player.DrawPile, ZeroCost).AddKeyword(CardKeyword.Innate);
        }
        cs.Player.TurnNumber = 1;
        cell.BeforeSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(2, cs.Player.Hand.Cards.Count, "PowerCell takes two cards");
        return cs.Player.Hand.Cards.Contains(plain);
    }

    public static JossPaper JossPaperAfterFiveExhausts(CombatState cs)
    {
        var joss = Equip(cs, new JossPaper());
        for (int i = 0; i < 4; i++)
        {
            AddCard(cs, cs.Player.DrawPile, Skill);
        }
        var exhausted = AddCard(cs, cs.Player.ExhaustPile, Skill);
        for (int i = 0; i < 5; i++)
        {
            joss.AfterCardExhausted(cs, exhausted, false);
        }
        return joss;
    }
}

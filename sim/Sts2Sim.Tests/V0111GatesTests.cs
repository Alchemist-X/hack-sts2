using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Choice;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

// The v0.111.0 rules path of models the first migration wave edited in place to v0.113.0 (docs/version-migration-playbook.md,
// "Gating old rules"). Each test pins the PRE-MIGRATION behaviour (commit 06a2c25) with citations into the v0.111.0
// decompile (output/server-bootstrap/linux-decompiled); the v0.113.0 expectations stay in the Content_*v0113* tests.
[RulesVersion("0.111.0")]
public static class V0111GatesTests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    public static void Test_V0111Gates_CardValuesFollowTheOldDecompile()
    {
        var phantomBlades = new CardInstance(CardRegistry.Get(PhantomBlades.CardId), 1);
        Assert.Equal(9m, phantomBlades.Vars[PhantomBlades.PhantomBladesPowerKey].BaseValue, "v0.111.0 PhantomBlades.cs:118 power 9");
        phantomBlades.Upgrade();
        Assert.Equal(12m, phantomBlades.Vars[PhantomBlades.PhantomBladesPowerKey].BaseValue, "v0.111.0 PhantomBlades.cs:141 upgrade +3");

        var speedster = new CardInstance(CardRegistry.Get(Speedster.CardId), 2);
        Assert.Equal(2m, speedster.Vars[Speedster.PowerVarName].BaseValue, "v0.111.0 Speedster.cs:81 power 2");

        var mementoMori = new CardInstance(CardRegistry.Get(MementoMori.CardId), 3);
        Assert.True(mementoMori.Def is MementoMoriV0111, "the frozen v0.111.0 copy");
        Assert.Equal(1, mementoMori.EnergyCost.Base, "v0.111.0 MementoMori cost 1");
        Assert.Equal(TargetType.AnyEnemy, mementoMori.TargetType, "v0.111.0 MementoMori AnyEnemy");
        Assert.False(mementoMori.HasKeyword(CardKeyword.Sly), "no Sly before v0.113.0");
        Assert.Equal(9m, mementoMori.Vars.CalculationBase.BaseValue, "CalculationBase 9");
        Assert.Equal(4m, mementoMori.Vars.ExtraDamage.BaseValue, "ExtraDamage 4");
        mementoMori.Upgrade();
        Assert.Equal(11m, mementoMori.Vars.CalculationBase.BaseValue, "upgrade +2");
        Assert.Equal(5m, mementoMori.Vars.ExtraDamage.BaseValue, "upgrade +1");
    }

    public static void Test_V0111Gates_MementoMoriScalesWithDiscardsThisTurn()
    {
        var cs = NewCombat();
        var target = AddMonster(cs, 60);
        var mementoMori = cs.CreateCard(MementoMori.CardId, cs.Player);
        cs.Player.Hand.AddInternal(mementoMori); // CalculatedVar counts only for a card in combat
        mementoMori.OnPlay(cs, new CardPlay(cs, mementoMori, target));
        Assert.Equal(51, target.CurrentHp, "9 damage with no discard this turn");
        for (int i = 0; i < 2; i++)
        {
            cs.History.AppendCardDiscarded(cs, cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        mementoMori.OnPlay(cs, new CardPlay(cs, mementoMori, target));
        Assert.Equal(34, target.CurrentHp, "9 + 2 x 4 = 17 damage after two discards");
    }

    public static void Test_V0111Gates_PhantomBladesPowerGivesShivsPermanentRetain()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var shiv = cs.CreateCard(Shiv.CardId, cs.Player);
        cs.Player.Hand.AddInternal(shiv);
        Assert.False(shiv.HasKeyword(CardKeyword.Retain), "a shiv has no Retain of its own");
        var power = PowerCmd.Apply(cs, PhantomBlades.PhantomBladesPowerId, cs.Player, 9m, cs.Player, null);
        Assert.True(power is PhantomBladesPowerV0111, "the frozen v0.111.0 copy");
        // v0.111.0 Models.Powers/PhantomBladesPower.cs:45-55: CardCmd.ApplyKeyword on every shiv when applied
        Assert.True(shiv.HasKeyword(CardKeyword.Retain), "AfterApplied writes Retain onto the card itself");
        var later = cs.CreateCard(Shiv.CardId, cs.Player);
        power!.AfterCardEnteredCombat(cs, later);
        Assert.True(later.HasKeyword(CardKeyword.Retain), "v0.111.0 PhantomBladesPower.cs:31-42: a shiv entering combat gets Retain");
    }

    public static void Test_V0111Gates_TunnelerBelowMove()
    {
        Assert.Equal(23, Tunneler.FromBelowDamage(NewMonsterCombat(0)), "v0.111.0 Tunneler.cs:523 BelowDamage 23");
        Assert.Equal(26, Tunneler.FromBelowDamage(NewMonsterCombat(10)), "v0.111.0 Tunneler.cs:523 BelowDamage 26 (Deadly)");
        var cs = NewMonsterCombat(0);
        var sm = MonsterRegistry.Get(Tunneler.MonsterIdEntry).GenerateMoveStateMachine(cs, null!);
        Assert.True(sm.States.ContainsKey(Tunneler.BelowMoveIdV0111), "v0.111.0 Tunneler.cs:543 BELOW_MOVE");
        Assert.False(sm.States.ContainsKey(Tunneler.FromBelowMoveId), "FROM_BELOW_MOVE is the v0.113.0 name");
    }

    public static void Test_V0111Gates_DoorsLightUpgradesTwoRandomCards()
    {
        var rs = NewRun(21UL);
        var answerer = new CountingAnswerer();
        rs.Choice.Answerer = answerer;
        var ev = EventRegistry.Create(DoorsOfLightAndDark.EventId);
        ev.BeginEvent(rs, rs.Players[0], false);
        ev.ChooseOption(rs, 0);
        Assert.Equal(0, answerer.Prompts, "v0.111.0 DoorsOfLightAndDark.cs:123-131: no prompt");
        Assert.Equal(DoorsOfLightAndDark.Cards, rs.Players[0].Deck.Count(c => c.IsUpgraded), "two random cards upgraded");
    }

    public static void Test_V0111Gates_EventOptionPlaceholdersFollowTheRunsVersion()
    {
        const string light = "DOORS_OF_LIGHT_AND_DARK.pages.INITIAL.options.LIGHT";
        Assert.SequenceEqual(new[] { "Cards" }, EventOptionVars.NamesOf(light, GameVersions.V0111)!, "the v0.111.0 button names {Cards}");
        Assert.Null(EventOptionVars.NamesOf(light, GameVersions.V0113), "the v0.113.0 button names no number");
        Assert.Null(EventOptionVars.NamesOf("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.options.BEAT_UP", GameVersions.V0111), "no placeholder in v0.111.0");
        Assert.SequenceEqual(new[] { "BeatUpCurseCount" }, EventOptionVars.NamesOf("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.options.BEAT_UP", GameVersions.V0113)!);
    }

    public static void Test_V0111Gates_SpoilsMapNoteKeepsItsOldText()
    {
        // fidelity notes are written into the canonical state (the state hash): the v0.111.0 run keeps the 06a2c25 text
        Assert.True(SpoilsMap.QuestOverlaySite.StartsWith(SpoilsMap.QuestOverlaySiteV0111, StringComparison.Ordinal));
        Assert.True(SpoilsMap.QuestOverlaySiteV0111.EndsWith("so the marker is not added", StringComparison.Ordinal));
    }

    private sealed class CountingAnswerer : IChoiceAnswerer
    {
        public int Prompts { get; private set; }

        public ChoiceAnswer Answer(ChoicePrompt prompt)
        {
            Prompts++;
            return new ChoiceAnswer(new[] { 0 }, false);
        }
    }

    private static RunState NewRun(ulong seed)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 60, 80, 3);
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
            var card = new CardInstance(CardRegistry.Get(id), rs.AllocateCardInstanceId());
            card.AttachTo(player);
            player.Deck.Add(card);
        }
        player.Gold = 300;
        return rs;
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 70, 70, 3);
        player.Energy = 3;
        var cs = new CombatState(player, "V0111_GATES", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static CombatState NewMonsterCombat(int ascension)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, StartingDecks.IroncladMaxEnergy);
        var cs = new CombatState(player, "V0111_GATES_MONSTERS", ascension, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.CurrentSide = CombatSide.Player;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("V0111_GATES_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("V0111_GATES_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}

// The frozen-copy mechanism itself (RulesUntilAttribute): ids, counts and the GameVersions.Default path are unchanged.
public static class V0111GatesRegistryTests
{
    public static void Test_V0111GatesRegistry_CopiesResolveOnlyUnderTheirVersion()
    {
        Assert.True(CardRegistry.Get(MementoMori.CardId) is MementoMori, "current rules: the current class");
        Assert.True(PowerRegistry.Create(PhantomBlades.PhantomBladesPowerId) is PhantomBladesPower, "current rules: the current power");
        int cards = CardRegistry.AllIds.Count;
        int powers = PowerRegistry.Count;
        using (GameVersions.Use(GameVersions.V0111))
        {
            Assert.True(CardRegistry.Get(MementoMori.CardId) is MementoMoriV0111, "v0.111.0: the frozen copy");
            Assert.True(CardRegistry.TryGet(MementoMori.CardId, out var d) && d is MementoMoriV0111, "TryGet too");
            Assert.True(PowerRegistry.Create(PhantomBlades.PhantomBladesPowerId) is PhantomBladesPowerV0111, "v0.111.0: the frozen power");
            Assert.Equal(typeof(PhantomBladesPowerV0111), PowerRegistry.TypeOf(PhantomBlades.PhantomBladesPowerId));
            Assert.Equal(cards, CardRegistry.AllIds.Count, "copies add no id");
            Assert.Equal(powers, PowerRegistry.Count, "copies add no id");
            var current = CardRegistry.Defs.GetCurrent(MementoMori.CardId);
            Assert.True(new CardInstance(current, 1).Def is MementoMoriV0111, "a cached current model becomes the copy");
            Assert.True(CardPools.Silent.AllCards.Any(c => c is MementoMoriV0111), "pools hand out the copy");
            Assert.False(CardPools.Silent.AllCards.Any(c => c is MementoMori), "and not the current model");
        }
        Assert.True(CardPools.Silent.AllCards.Any(c => c is MementoMori), "current rules: pools hand out the current model");
        Assert.True(new CardInstance(CardRegistry.Get(MementoMori.CardId), 1).Def is MementoMori);
        Assert.False(GameVersions.IsIncluded(typeof(MementoMoriV0111), GameVersions.V0113), "never in the default tables");
        Assert.True(GameVersions.IsIncluded(typeof(MementoMoriV0111), GameVersions.V0111));
    }

    public static void Test_V0111GatesRegistry_RulesUntilCoversItsRange()
    {
        var until = new RulesUntilAttribute(GameVersions.V0111);
        Assert.True(until.Covers("0.111.0"));
        Assert.True(until.Covers("0.107.1"));
        Assert.False(until.Covers("0.113.0"));
        var between = new RulesUntilAttribute(GameVersions.V0113) { From = "0.112.0" };
        Assert.False(between.Covers("0.111.0"));
        Assert.True(between.Covers("0.113.0"));
        Assert.False(between.Covers("0.115.0"));
    }
}

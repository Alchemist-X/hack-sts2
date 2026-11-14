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

namespace Sts2Sim.Tests;

// v0.111.0 -> v0.113.0, batch 3, second porter (env/v0113-p7): sim/specs/content/v0113-batch3-p7.md.
public static class Content_v0113_batch3_p7Tests
{
    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_B3P7_TEST_MONSTER")
        {
        }

        public override int MinInitialHp(CombatState cs) => 50;

        public override int MaxInitialHp(CombatState cs) => 50;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    [SimExclude]
    private sealed class CardDouble : CardDef
    {
        private readonly bool _gainsBlock;

        public CardDouble(string id, bool gainsBlock = false, int cost = 1)
            : base(id, cost, CardType.Skill, CardRarity.Common, TargetType.Self)
        {
            _gainsBlock = gainsBlock;
        }

        public override bool GainsBlock => _gainsBlock;

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        var run = RunState.CreateStandalone(player, new RunRngSet(4243UL), 0, null);
        var cs = new CombatState(run, player, "V0113_B3P7_TEST");
        cs.IsInProgress = true;
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble(), 50, 50, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    public static void Test_V0113B3P7_ByrdineIsVersionExclusive()
    {
        var relic = new Byrdine();
        Assert.Equal("BYRDINE", relic.Id);
        Assert.Equal("BYRDINE", DeterministicHash.Slugify(nameof(Byrdine)));
        Assert.True(RelicRegistry.Models.Contains(Byrdine.RelicId), $"BYRDINE is in the {GameVersions.Default} registry (Default flipped to 0.113.0)");
        Assert.False(GameVersions.IsIncluded(typeof(Byrdine), GameVersions.V0111));
        Assert.True(GameVersions.IsIncluded(typeof(Byrdine), "0.113.0"));
        Assert.True(relic.AddsPet && relic.SpawnsPets && relic.HasUponPickupEffect, "pet relic flags (Models.Relics/Byrdine.cs:279-285)");
        Assert.Equal(RelicRarity.Event, relic.Rarity);
        Assert.Equal("hair/v1", relic.Hair, "Hair defaults to HairOptions[0]");
    }

    public static void Test_V0113B3P7_ByrdineWithoutSwoopsOnlySummons()
    {
        // No BYRD_SWOOP anywhere: nothing is transformed. The pet (BYRDINE_MONSTER, batch 4) is summoned only when the
        // monster registry has it, so on a branch without it the pickup is a no-op rather than a throw.
        var cs = NewCombat();
        var relic = new Byrdine();
        relic.AttachTo(cs.Player);
        cs.Player.Relics.Add(relic);
        int deckBefore = cs.Player.Deck.Count;
        relic.AfterObtained(cs.Run);
        Assert.Equal(deckBefore, cs.Player.Deck.Count);
        if (!MonsterRegistry.TryGet(Byrdine.PetMonsterId, out _))
        {
            Assert.Equal(1, cs.Monsters.Count, "no pet without BYRDINE_MONSTER");
        }
    }

    public static void Test_V0113B3P7_FoolRelicsAreVersionExclusive()
    {
        foreach (var relic in new RelicModel[] { new BizarreLamp(), new Fertilizer(), new ExerciseMat() })
        {
            Assert.True(RelicRegistry.Models.Contains(relic.Id), $"{relic.Id} is in the {GameVersions.Default} registry");
            Assert.False(GameVersions.IsIncluded(relic.GetType(), GameVersions.V0111), $"{relic.Id} stays out of the 0.111.0 registry");
            Assert.True(GameVersions.IsIncluded(relic.GetType(), "0.113.0"), $"{relic.Id} is in the 0.113.0 registry");
            Assert.Equal(relic.Id, DeterministicHash.Slugify(relic.GetType().Name), $"{relic.Id} slug");
        }
        Assert.Equal(RelicRarity.Shop, new BizarreLamp().Rarity);
        Assert.Equal(RelicRarity.Rare, new Fertilizer().Rarity);
    }

    public static void Test_V0113B3P7_FertilizerGivesStrengthForGeneratedSadnessOnly()
    {
        var cs = NewCombat();
        var relic = new Fertilizer();
        relic.AttachTo(cs.Player);
        cs.Player.Relics.Add(relic);
        var sadness = new CardInstance(new CardDouble("SADNESS"), cs.AllocateCardInstanceId());
        sadness.AttachTo(cs.Player);
        var other = new CardInstance(new CardDouble("V0113_B3P7_OTHER"), cs.AllocateCardInstanceId());
        other.AttachTo(cs.Player);
        relic.AfterCardGeneratedForCombat(cs, other, cs.Player);
        Assert.False(cs.Player.HasPower<StrengthPower>(), "other generated card: nothing");
        relic.AfterCardGeneratedForCombat(cs, sadness, null);
        Assert.False(cs.Player.HasPower<StrengthPower>(), "SADNESS generated by nobody: nothing");
        relic.AfterCardGeneratedForCombat(cs, sadness, cs.Player);
        Assert.Equal(1, cs.Player.GetPowerAmount<StrengthPower>(), "Fertilizer.cs:100 Strength 1");
        relic.AfterCardGeneratedForCombat(cs, sadness, cs.Player);
        Assert.Equal(2, cs.Player.GetPowerAmount<StrengthPower>(), "stacks per generated SADNESS");
    }

    public static void Test_V0113B3P7_StretchPowerIsVersionExclusive()
    {
        Assert.Equal("STRETCH_POWER", DeterministicHash.Slugify(nameof(StretchPower)));
        Assert.True(GameVersions.IsIncluded(typeof(StretchPower), "0.113.0"));
        Assert.False(GameVersions.IsIncluded(typeof(StretchPower), GameVersions.V0111));
    }

    public static void Test_V0113B3P7_ExerciseMatAppliesSixStretchOnTurnOne()
    {
        var cs = NewCombat();
        var relic = new ExerciseMat();
        relic.AttachTo(cs.Player);
        cs.Player.Relics.Add(relic);
        cs.Player.TurnNumber = 1;
        relic.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Monsters[0] });
        Assert.False(cs.Player.HasPower<StretchPower>(), "owner not a participant: nothing");
        relic.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(6, cs.Player.GetPowerAmount<StretchPower>(), "ExerciseMat.cs:93 Stretch 6");
        cs.Player.TurnNumber = 2;
        relic.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(6, cs.Player.GetPowerAmount<StretchPower>(), "turn 2: nothing");
    }

    public static void Test_V0113B3P7_StretchBoostsOneBlockPlayThenIsSpent()
    {
        var cs = NewCombat();
        var stretch = Assert.NotNull(PowerCmd.Apply<StretchPower>(cs, cs.Player, 6m, cs.Player, null));
        var block = new CardInstance(new CardDouble("V0113_B3P7_BLOCK", gainsBlock: true), cs.AllocateCardInstanceId());
        block.AttachTo(cs.Player);
        var other = new CardInstance(new CardDouble("V0113_B3P7_NOBLOCK"), cs.AllocateCardInstanceId());
        other.AttachTo(cs.Player);

        // a card that gains no block does not claim the power
        var otherPlay = new CardPlay(cs, other, null);
        stretch.BeforeCardPlayed(cs, otherPlay);
        Assert.True(stretch.PlayToModify == null, "non-block card does not claim the power");

        var play = new CardPlay(cs, block, null);
        stretch.BeforeCardPlayed(cs, play);
        Assert.Equal(0m, stretch.ModifyBlockAdditive(cs, cs.Player, 5m, ValueProp.Move | ValueProp.Unpowered, block, play), "unpowered block: no bonus");
        Assert.Equal(6m, stretch.ModifyBlockAdditive(cs, cs.Player, 5m, ValueProp.Move, block, play), "powered card block +6");
        Assert.Equal(0m, stretch.ModifyBlockAdditive(cs, cs.Player, 5m, ValueProp.Move, other, otherPlay), "another play while one is claimed: nothing");
        stretch.AfterCardPlayed(cs, play);
        Assert.False(cs.Player.HasPower<StretchPower>(), "the 6 held at the start of the play are spent");
    }

    public static void Test_V0113B3P7_StretchWithoutBonusIsKept()
    {
        var cs = NewCombat();
        var stretch = Assert.NotNull(PowerCmd.Apply<StretchPower>(cs, cs.Player, 6m, cs.Player, null));
        var block = new CardInstance(new CardDouble("V0113_B3P7_BLOCK", gainsBlock: true), cs.AllocateCardInstanceId());
        block.AttachTo(cs.Player);
        var play = new CardPlay(cs, block, null);
        stretch.BeforeCardPlayed(cs, play);
        stretch.AfterCardPlayed(cs, play);
        Assert.Equal(6, cs.Player.GetPowerAmount<StretchPower>(), "no bonus block granted -> amount kept");
        Assert.Equal(6m, stretch.ModifyBlockAdditive(cs, cs.Player, 5m, ValueProp.Move, block, null), "block outside a play: bonus, not spent");
    }

    public static void Test_V0113B3P7_YouAreMineDebuffsFromTurnTwoThenLeaves()
    {
        Assert.Equal("YOU_ARE_MINE_POWER", DeterministicHash.Slugify(nameof(YouAreMinePower)));
        Assert.False(GameVersions.IsIncluded(typeof(YouAreMinePower), GameVersions.V0111));
        var cs = NewCombat();
        var power = Assert.NotNull(PowerCmd.Apply<YouAreMinePower>(cs, cs.Player, 3m, cs.Monsters[0], null));
        cs.Player.TurnNumber = 1;
        power.AfterPlayerTurnStart(cs, cs.Player);
        Assert.False(cs.Player.HasPower<WeakPower>(), "turn 1: nothing");
        Assert.True(cs.Player.HasPower<YouAreMinePower>(), "turn 1: kept");
        cs.Player.TurnNumber = 2;
        power.AfterPlayerTurnStart(cs, cs.Player);
        Assert.Equal(3, cs.Player.GetPowerAmount<WeakPower>());
        Assert.Equal(3, cs.Player.GetPowerAmount<VulnerablePower>());
        Assert.Equal(3, cs.Player.GetPowerAmount<FrailPower>());
        Assert.False(cs.Player.HasPower<YouAreMinePower>(), "removed after triggering");
    }

    public static void Test_V0113B3P7_SimpletonAutoPlaysTheCheapestCards()
    {
        Assert.Equal("SIMPLETON_POWER", DeterministicHash.Slugify(nameof(SimpletonPower)));
        Assert.False(GameVersions.IsIncluded(typeof(SimpletonPower), GameVersions.V0111));
        var cs = NewCombat();
        var expensive = new CardInstance(new CardDouble("V0113_B3P7_COST2", cost: 2), cs.AllocateCardInstanceId());
        var cheapA = new CardInstance(new CardDouble("V0113_B3P7_COST1A", cost: 1), cs.AllocateCardInstanceId());
        var cheapB = new CardInstance(new CardDouble("V0113_B3P7_COST1B", cost: 1), cs.AllocateCardInstanceId());
        foreach (var c in new[] { expensive, cheapA, cheapB })
        {
            c.AttachTo(cs.Player);
            cs.Player.Hand.AddInternal(c);
        }
        var power = Assert.NotNull(PowerCmd.Apply<SimpletonPower>(cs, cs.Player, 1m, cs.Player, null));
        power.AfterAutoPostPlayPhaseEntered(cs, cs.Player);
        Assert.Equal(2, cs.Player.Hand.Cards.Count, "one card auto-played");
        Assert.True(cs.Player.Hand.Cards.Contains(expensive), "the cost-2 card stays while a cost-1 card is in hand");
        PowerCmd.Apply<SimpletonPower>(cs, cs.Player, 1m, cs.Player, null);
        power.AfterAutoPostPlayPhaseEntered(cs, cs.Player);
        Assert.Equal(0, cs.Player.Hand.Cards.Count, "Amount 2: the other cost-1 card, then the cost-2 card");
    }

    public static void Test_V0113B3P7_ChoBarbsGrantsThornsUntilTheEnemyTurnEnds()
    {
        Assert.Equal("CHO_BARBS_POWER", DeterministicHash.Slugify(nameof(ChoBarbsPower)));
        Assert.False(GameVersions.IsIncluded(typeof(ChoBarbsPower), GameVersions.V0111));
        var cs = NewCombat();
        PowerCmd.Apply<ThornsPower>(cs, cs.Player, 2m, cs.Player, null);
        var barbs = Assert.NotNull(PowerCmd.Apply<ChoBarbsPower>(cs, cs.Player, 3m, cs.Player, null));
        Assert.Equal(5, cs.Player.GetPowerAmount<ThornsPower>(), "2 own + 3 temporary");
        PowerCmd.Apply<ChoBarbsPower>(cs, cs.Player, 1m, cs.Player, null);
        Assert.Equal(6, cs.Player.GetPowerAmount<ThornsPower>(), "stacking mirrors into Thorns");
        barbs.AfterSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(4, cs.Player.GetPowerAmount<ChoBarbsPower>(), "own side's turn end: kept");
        barbs.AfterSideTurnEnd(cs, CombatSide.Enemy, new CreatureState[] { cs.Monsters[0] });
        Assert.False(cs.Player.HasPower<ChoBarbsPower>(), "enemy turn end: removed");
        Assert.Equal(2, cs.Player.GetPowerAmount<ThornsPower>(), "the temporary 4 Thorns are taken back");
    }

    public static void Test_V0113B3P7_LagavulinMatriarchDominionDrainsOnceAtPlayerTurnEnd()
    {
        Assert.Equal("LAGAVULIN_MATRIARCH_DOMINION_POWER", DeterministicHash.Slugify(nameof(LagavulinMatriarchDominionPower)));
        Assert.False(GameVersions.IsIncluded(typeof(LagavulinMatriarchDominionPower), GameVersions.V0111));
        var cs = NewCombat();
        var power = Assert.NotNull(PowerCmd.Apply<LagavulinMatriarchDominionPower>(cs, cs.Player, 2m, cs.Monsters[0], null));
        power.AfterSideTurnEnd(cs, CombatSide.Enemy, new CreatureState[] { cs.Monsters[0] });
        Assert.True(cs.Player.HasPower<LagavulinMatriarchDominionPower>(), "enemy turn end: nothing");
        power.AfterSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(-2, cs.Player.GetPowerAmount<StrengthPower>());
        Assert.Equal(-2, cs.Player.GetPowerAmount<DexterityPower>());
        Assert.False(cs.Player.HasPower<LagavulinMatriarchDominionPower>(), "removed after draining");
    }

    public static void Test_V0113B3P7_HiddenRootsGivesStretchEachOwnTurn()
    {
        Assert.False(GameVersions.IsIncluded(typeof(HiddenRootsPower), GameVersions.V0111));
        var cs = NewCombat();
        var power = Assert.NotNull(PowerCmd.Apply<HiddenRootsPower>(cs, cs.Player, 2m, cs.Player, null));
        power.AfterSideTurnStart(cs, CombatSide.Enemy, new CreatureState[] { cs.Monsters[0] });
        Assert.False(cs.Player.HasPower<StretchPower>());
        power.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        power.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(4, cs.Player.GetPowerAmount<StretchPower>());
    }

    public static void Test_V0113B3P7_GodByrdHitsAllEnemiesNextTurnThenLeaves()
    {
        Assert.Equal("GOD_BYRD_POWER", DeterministicHash.Slugify(nameof(GodByrdPower)));
        Assert.False(GameVersions.IsIncluded(typeof(GodByrdPower), GameVersions.V0111));
        var cs = NewCombat();
        var power = Assert.NotNull(PowerCmd.Apply<GodByrdPower>(cs, cs.Player, 30m, cs.Player, null));
        power.AmountOnTurnStart = 0;
        power.AfterPlayerTurnStart(cs, cs.Player);
        Assert.Equal(50, cs.Monsters[0].CurrentHp, "applied this turn (AmountOnTurnStart 0): nothing");
        power.AmountOnTurnStart = 30;
        power.AfterPlayerTurnStart(cs, cs.Player);
        Assert.Equal(20, cs.Monsters[0].CurrentHp, "30 unpowered");
        Assert.False(cs.Player.HasPower<GodByrdPower>(), "removed");
    }
}

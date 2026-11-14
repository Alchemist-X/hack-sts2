using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// Group C of the v0.111.0 gates (monsters, powers, events): the PRE-MIGRATION behaviour (commit 06a2c25) under v0.111.0 rules,
// with citations into the v0.111.0 decompile (output/server-bootstrap/linux-decompiled). The v0.113.0 expectations stay in the
// Content_*v0113* tests (Content_monsters_v0113Tests, Content_events_v0113Tests, Content_powers_3457Tests).
[RulesVersion("0.111.0")]
public static class V0111GatesGroupCTests
{
    public static void Test_V0111GatesC_InfestedPrismRadiatesAndPulsateBlocks()
    {
        // v0.111.0 Models.Monsters/InfestedPrism.cs:516-523: JAB -> RADIATE -> WHIRLWIND -> PULSATE -> JAB
        var cs = NewCombat(0, 7UL);
        var prism = SpawnAndAdd(cs, InfestedPrism.MonsterIdEntry);
        Assert.Equal(InfestedPrism.JabMoveId, prism.Ai.NextMove!.Id);
        void Step(string expectedNext)
        {
            MonsterLifecycle.PerformMove(cs, prism);
            MonsterLifecycle.RollMove(cs, prism);
            Assert.Equal(expectedNext, prism.Ai.NextMove!.Id);
        }
        Step(InfestedPrism.RadiateMoveIdV0111);
        prism.Block = 0;
        Step(InfestedPrism.WhirlwindMoveId);
        Assert.Equal(11, prism.Block, "v0.111.0 InfestedPrism.cs:492 Radiate block 11");
        Step(InfestedPrism.PulsateMoveId);
        prism.Block = 0;
        Step(InfestedPrism.JabMoveId);
        Assert.Equal(20, prism.Block, "v0.111.0 InfestedPrism.cs:488 Pulsate block 20");
        Assert.False(cs.Player.HasPower<VulnerablePower>(), "v0.111.0 Pulsate applies no Vulnerable");
    }

    public static void Test_V0111GatesC_RocketKeepsTheOldMoveIds()
    {
        // v0.111.0 Models.Monsters/Rocket.cs:662-671 (same cycle the 06a2c25 port pinned)
        var cs = NewCombat(0, 5UL);
        var rocket = SpawnAndAdd(cs, Rocket.MonsterIdEntry);
        Assert.Equal("TARGETING_RETICLE_MOVE", rocket.Ai.NextMove!.Id);
        string[] expected = { "PRECISION_BEAM_MOVE", "CHARGE_UP_MOVE", "LASER_MOVE", "RECHARGE_MOVE", "TARGETING_RETICLE_MOVE" };
        foreach (var id in expected)
        {
            MonsterLifecycle.PerformMove(cs, rocket);
            MonsterLifecycle.RollMove(cs, rocket);
            Assert.Equal(id, rocket.Ai.NextMove!.Id);
        }
    }

    public static void Test_V0111GatesC_AxebotHpRange()
    {
        // v0.111.0 Models.Monsters/Axebot.cs:453-455
        var def = MonsterRegistry.Get(Axebot.MonsterIdEntry);
        Assert.Equal(70, def.MinInitialHp(NewCombat(0, 3UL)));
        Assert.Equal(78, def.MaxInitialHp(NewCombat(0, 3UL)));
        Assert.Equal(76, def.MinInitialHp(NewCombat(10, 3UL)));
        Assert.Equal(86, def.MaxInitialHp(NewCombat(10, 3UL)));
    }

    public static void Test_V0111GatesC_FrozenPowerCopiesResolve()
    {
        Assert.True(PowerRegistry.Create(DrawCardsNextTurnPowerV0111.PowerId) is DrawCardsNextTurnPowerV0111, "DRAW_CARDS_NEXT_TURN_POWER copy");
        Assert.True(PowerRegistry.Create(JugglingPowerV0111.PowerId) is JugglingPowerV0111, "JUGGLING_POWER copy");
        Assert.True(PowerRegistry.Create(SicEmPowerV0111.PowerId) is SicEmPowerV0111, "SIC_EM_POWER copy");
        // v0.111.0 Models.Powers/SicEmPower.cs: no InstanceType override (v0.113.0 SicEmPower.cs:167 InstancedPerApplier)
        Assert.Equal(PowerInstanceType.None, PowerRegistry.Create(SicEmPowerV0111.PowerId).InstanceType);
    }

    public static void Test_V0111GatesC_JugglingClonesTheThirdAttackBeforeThePlay()
    {
        // restored from 06a2c25 Content_powers_3457Tests.Test_Content_powers_3457_JugglingClonesTheThirdAttack (v0.111.0
        // Models.Powers/JugglingPower.cs: BeforeCardPlayed makes the clones)
        var cs = NewPowerCombat();
        var juggling = (JugglingPowerV0111)Assert.NotNull(PowerCmd.Apply(cs, JugglingPowerV0111.PowerId, cs.Player, 1m, cs.Player, null));
        for (int i = 0; i < 3; i++)
        {
            var card = OwnedAttack(cs, 900 + i);
            cs.Player.PlayPile.AddInternal(card);
            juggling.BeforeCardPlayed(cs, new CardPlay(cs, card, cs.Monsters[0]));
            Assert.Equal(i == 2 ? 1 : 0, cs.Player.Hand.Count, "only the third Attack is cloned");
        }
        Assert.Equal("V0111C_TEST_ATTACK", cs.Player.Hand[0].Id);
        Assert.Equal(3, juggling.AttacksPlayedThisTurn);
        juggling.AfterSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(0, juggling.AttacksPlayedThisTurn);
    }

    public static void Test_V0111GatesC_DrawCardsNextTurnRemovesItselfAtTurnStart()
    {
        // v0.111.0 Models.Powers/DrawCardsNextTurnPower.cs:105 (AfterSideTurnStart), not AfterModifyingHandDraw
        var cs = NewPowerCombat();
        var power = Assert.NotNull(PowerCmd.Apply(cs, DrawCardsNextTurnPowerV0111.PowerId, cs.Player, 2m, cs.Player, null));
        power.AfterModifyingHandDraw(cs);
        Assert.True(cs.Player.Powers.Contains(power), "v0.111.0 has no AfterModifyingHandDraw removal");
        power.AmountOnTurnStart = 2;
        power.AfterSideTurnStart(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.False(cs.Player.Powers.Contains(power), "removed at the owner's turn start");
    }

    public static void Test_V0111GatesC_PowerClausesFollowTheOldDecompile()
    {
        var cs = NewPowerCombat();
        var monster = cs.Monsters[0];

        // v0.111.0 Models.Powers/RitualPower.cs:116-123: an enemy's Ritual is "just applied" on any side's turn
        var ritual = (RitualPower)Assert.NotNull(PowerCmd.Apply(cs, RitualPower.PowerId, monster, 1m, monster, null));
        Assert.Equal(CombatSide.Player, cs.CurrentSide);
        Assert.True(ritual.WasJustAppliedByEnemy, "v0.111.0: no enemy-side check");

        // v0.111.0 Models.Powers/BufferPower.cs:84-90: every HP loss of the owner is prevented, Brightest Flame's too
        var buffer = (BufferPower)Assert.NotNull(PowerCmd.Apply(cs, BufferPower.PowerId, cs.Player, 1m, cs.Player, null));
        var flame = new CardInstance(CardRegistry.Get(BrightestFlame.CardId), 990);
        Assert.Equal(0m, buffer.ModifyHpLostAfterOstyLate(cs.Run!, cs.Player, 5m, ValueProp.Unblockable | ValueProp.Unpowered | ValueProp.Move, null, flame));
    }

    public static void Test_V0111GatesC_EventNumbersFollowTheRunsVersion()
    {
        var rs = NewRun(11UL);
        Assert.False(rs.IsV0113);
        // v0.111.0 Models.Events/WaterloggedScriptorium.cs:314 and ZenWeaver.cs:377 / :147
        Assert.Equal(99, WaterloggedScriptorium.PricklySpongeGoldFor(rs));
        Assert.Equal(50, ZenWeaver.BreathingTechniquesCostFor(rs));
        Assert.Equal(2, ZenWeaver.BreathingTechniquesCardsFor(rs));
        using (GameVersions.Use(GameVersions.V0113))
        {
            var rs113 = NewRun(11UL);
            Assert.True(rs113.IsV0113);
            Assert.Equal(WaterloggedScriptorium.PricklySpongeGold, WaterloggedScriptorium.PricklySpongeGoldFor(rs113));
            Assert.Equal(ZenWeaver.BreathingTechniquesCost, ZenWeaver.BreathingTechniquesCostFor(rs113));
            Assert.Equal(ZenWeaver.BreathingTechniquesCards, ZenWeaver.BreathingTechniquesCardsFor(rs113));
        }
    }

    public static void Test_V0111GatesC_WaterloggedSpongeUnlocksAt99Gold()
    {
        var rs = NewRun(12UL);
        rs.Players[0].Gold = 99;
        var ev = EventRegistry.Create(WaterloggedScriptorium.EventId);
        ev.BeginEvent(rs, rs.Players[0], false);
        Assert.True(ev.CurrentOptions.Any(o => o.TextKey.EndsWith(".PRICKLY_SPONGE", StringComparison.Ordinal)), "99 gold buys the sponge under v0.111.0");
    }

    public static void Test_V0111GatesC_AncientPoolsDrawOncePerPoolWithoutFilter()
    {
        // v0.111.0 Orobas / Pael / Tezcatara: rng.NextItem on each pool in order, no IsAllowed filter, no backfill
        var rs = NewRun(13UL);
        var pools = new[] { new List<string> { "A1", "A2", "A3" }, new List<string> { "B1", "B2" }, new List<string> { "C1", "C2", "C3", "C4" } };
        var rng = new Rng(99UL);
        var reference = new Rng(99UL);
        var options = pools.Select(p => p.Select(id => new EventOption("V0111C." + id, null)).ToList()).ToArray();
        var picked = AncientOptionPoolsProbe.Pick(rs, rng, options[0], options[1], options[2]);
        var expected = options.Select(p => reference.NextItem((IEnumerable<EventOption>)p)!).ToList();
        Assert.SequenceEqual(expected.Select(o => o.TextKey), picked.Select(o => o.TextKey));
        Assert.Equal(reference.Counter, rng.Counter, "exactly three draws");
    }

    private static class AncientOptionPoolsProbe
    {
        public static IReadOnlyList<EventOption> Pick(RunState rs, Rng rng, List<EventOption> a, List<EventOption> b, List<EventOption> c)
            => AncientOptionPools.GetOptionsFromThreePools(rs, rng, a, b, c);
    }

    private static RunState NewRun(ulong seed)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 60, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(seed), 0);
        player.PlayerRng = new PlayerRngSet(seed + 1);
        player.PlayerOdds = new PlayerOddsSet(player.PlayerRng, 0);
        foreach (var id in StartingDecks.Ironclad)
        {
            var card = new CardInstance(CardRegistry.Get(id), rs.AllocateCardInstanceId());
            card.AttachTo(player);
            player.Deck.Add(card);
        }
        player.Gold = 300;
        return rs;
    }

    private static CombatState NewCombat(int ascension, ulong seed)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, StartingDecks.IroncladMaxEnergy);
        var cs = new CombatState(player, "V0111_GATES_C", ascension, new RunRngSet(new Rng(seed)));
        cs.NextCreatureId = 1;
        cs.CurrentSide = CombatSide.Player;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState SpawnAndAdd(CombatState cs, string monsterId)
    {
        var monster = MonsterSpawner.Spawn(cs, new MonsterSpawn(MonsterRegistry.Get(monsterId)));
        cs.Monsters.Add(monster);
        MonsterLifecycle.SetUpForCombat(cs, monster);
        MonsterLifecycle.AfterCreatureAdded(cs, monster);
        return monster;
    }

    private static CombatState NewPowerCombat()
    {
        var player = new PlayerState(0, "IRONCLAD", 80, 80, 3);
        var cs = new CombatState(player, "V0111_GATES_C_POWERS", 0, new RunRngSet(new Rng(3457UL)));
        cs.IsInProgress = true;
        cs.CurrentSide = CombatSide.Player;
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble(), 50, 50, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    private static CardInstance OwnedAttack(CombatState cs, int instanceId)
    {
        var card = new CardInstance(new AttackDouble(), instanceId);
        card.AttachTo(cs.Player);
        return card;
    }

    private sealed class AttackDouble : CardDef
    {
        public AttackDouble()
            : base("V0111C_TEST_ATTACK", 1, CardType.Attack, CardRarity.Basic, TargetType.AnyEnemy)
        {
        }

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0111C_TEST_MONSTER")
        {
        }

        public override int MinInitialHp(CombatState cs) => 50;

        public override int MaxInitialHp(CombatState cs) => 50;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}

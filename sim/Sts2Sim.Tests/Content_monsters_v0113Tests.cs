using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>Batch 4 of the v0.111.0 -> v0.113.0 port: monster number and move-set changes.</summary>
public static class Content_monsters_v0113Tests
{
    public static void Test_MonstersV0113_AxebotHpIsFixed()
    {
        foreach (int ascension in new[] { 0, 10 })
        {
            var cs = NewCombat(ascension, 3UL);
            var def = MonsterRegistry.Get(Axebot.MonsterIdEntry);
            Assert.Equal(def.MinInitialHp(cs), def.MaxInitialHp(cs), "Axebot max HP = min HP");
        }
        Assert.Equal(80, MonsterRegistry.Get(Axebot.MonsterIdEntry).MinInitialHp(NewCombat(10, 3UL)));
        Assert.Equal(70, MonsterRegistry.Get(Axebot.MonsterIdEntry).MinInitialHp(NewCombat(0, 3UL)));
    }

    public static void Test_MonstersV0113_TunnelerFromBelow()
    {
        Assert.Equal("FROM_BELOW_MOVE", Tunneler.FromBelowMoveId);
        Assert.Equal(24, Tunneler.FromBelowDamage(NewCombat(0, 1UL)));
        Assert.Equal(28, Tunneler.FromBelowDamage(NewCombat(10, 1UL)));
    }

    public static void Test_MonstersV0113_RocketMoveCycle()
    {
        var cs = NewCombat(0, 5UL);
        var rocket = SpawnAndAdd(cs, new MonsterSpawn(MonsterRegistry.Get(Rocket.MonsterIdEntry)));
        MonsterLifecycle.AfterCreatureAdded(cs, rocket);
        Assert.Equal(Rocket.CalculatingMoveId, rocket.Ai.NextMove!.Id);
        string[] expected = { Rocket.PreciseSmashMoveId, Rocket.ChargeUpMoveId, Rocket.RocketClawMoveId, Rocket.RechargeMoveId, Rocket.CalculatingMoveId };
        foreach (var id in expected)
        {
            MonsterLifecycle.PerformMove(cs, rocket);
            MonsterLifecycle.RollMove(cs, rocket);
            Assert.Equal(id, rocket.Ai.NextMove!.Id);
        }
    }

    public static void Test_MonstersV0113_InfestedPrismJabTwiceThenPulsateAppliesVulnerable()
    {
        var cs = NewCombat(0, 7UL);
        var prism = SpawnAndAdd(cs, new MonsterSpawn(MonsterRegistry.Get(InfestedPrism.MonsterIdEntry)));
        MonsterLifecycle.AfterCreatureAdded(cs, prism);
        Assert.Equal(InfestedPrism.JabMoveId, prism.Ai.NextMove!.Id);
        MonsterLifecycle.PerformMove(cs, prism);
        MonsterLifecycle.RollMove(cs, prism);
        Assert.Equal(InfestedPrism.Jab2MoveId, prism.Ai.NextMove!.Id);
        MonsterLifecycle.PerformMove(cs, prism);
        MonsterLifecycle.RollMove(cs, prism);
        Assert.Equal(InfestedPrism.WhirlwindMoveId, prism.Ai.NextMove!.Id);
        MonsterLifecycle.PerformMove(cs, prism);
        MonsterLifecycle.RollMove(cs, prism);
        Assert.Equal(InfestedPrism.PulsateMoveId, prism.Ai.NextMove!.Id);
        int block = prism.Block;
        MonsterLifecycle.PerformMove(cs, prism);
        Assert.True(cs.Player.HasPower<VulnerablePower>(), "Pulsate applies Vulnerable");
        Assert.Equal(block, prism.Block, "Pulsate no longer gains block");
    }

    public static void Test_MonstersV0113_NewPetMonstersAreVersionExclusive()
    {
        Assert.True(GameVersions.IsIncluded(typeof(Wuppy), "0.113.0"));
        Assert.False(GameVersions.IsIncluded(typeof(Wuppy), "0.111.0"));
        Assert.False(GameVersions.IsIncluded(typeof(ByrdineMonster), "0.111.0"));
    }

    public static void Test_MonstersV0113_PetMonstersMatchTheGame()
    {
        // Models.Monsters/Wuppy.cs:17-19 (50 HP, the Wuppy relic then sets its max and current HP), ByrdineMonster.cs:13-15
        // (9999 HP); both have one NOTHING_MOVE state that follows itself (:25-27 / :48-50).
        var cs = NewCombat(10, 5UL);
        foreach (var (id, hp) in new[] { (Wuppy.MonsterIdEntry, 50), (ByrdineMonster.MonsterIdEntry, 9999) })
        {
            var def = MonsterRegistry.Get(id);
            Assert.Equal(hp, def.MinInitialHp(cs), id);
            Assert.Equal(hp, def.MaxInitialHp(cs), id);
            var pet = MonsterSpawner.CreateCreature(cs, def, CombatSide.Player, null);
            Assert.Equal(hp, pet.MaxHp, id + " ally HP is not rolled");
            var sm = def.GenerateMoveStateMachine(cs, pet);
            Assert.Equal(1, sm.States.Count, id);
            Assert.Equal("NOTHING_MOVE", sm.InitialStateId, id);
        }
    }

    private static CombatState NewCombat(int ascension, ulong seed)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, StartingDecks.IroncladMaxEnergy);
        var cs = new CombatState(player, "CONTENT_MONSTERS_V0113_TEST", ascension, new RunRngSet(new Rng(seed)));
        cs.NextCreatureId = 1;
        cs.CurrentSide = CombatSide.Player;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState SpawnAndAdd(CombatState cs, MonsterSpawn spawn)
    {
        var monster = MonsterSpawner.Spawn(cs, spawn);
        cs.Monsters.Add(monster);
        MonsterLifecycle.SetUpForCombat(cs, monster);
        return monster;
    }
}

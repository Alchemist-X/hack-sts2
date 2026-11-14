using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.111.0 -> v0.113.0 kernel port (batch 1): the game-version switch and the rules it selects. Every v0.113.0 rule is
/// checked next to its v0.111.0 behaviour, which must stay as it was (old corpora replay).
/// </summary>
public static class V0113KernelTests
{
    // ---------------------------------------------------------------------------------------------- version switch

    public static void Test_V0113_GameVersionsCompareAndValidate()
    {
        Assert.True(GameVersions.IsV0113(GameVersions.V0113));
        Assert.False(GameVersions.IsV0113(GameVersions.V0111));
        Assert.True(GameVersions.IsAtLeast("0.113.0", "0.111.0"));
        Assert.False(GameVersions.IsAtLeast("0.111.0", "0.113.0"));
        Assert.Throws<ArgumentException>(() => new RunConfig("SEED", "SILENT", 10) { GameVersion = "0.112.0" });
        var config = new RunConfig("SEED", "SILENT", 10) { GameVersion = GameVersions.V0113 };
        Assert.True(config.IsV0113);
        Assert.Equal(GameVersions.IsV0113(GameVersions.Default), GameVersions.DefaultIsV0113, "DefaultIsV0113 follows Default");
    }

    public static void Test_V0113_ProcessVersionEnvSwitch()
    {
        // STS2_GAME_VERSION picks the process-wide rules (old-rules evaluations); unset = Default; unknown = loud failure
        Assert.Equal(GameVersions.Default, GameVersions.ResolveProcessDefault(null));
        Assert.Equal(GameVersions.Default, GameVersions.ResolveProcessDefault(" "));
        Assert.Equal(GameVersions.V0111, GameVersions.ResolveProcessDefault("0.111.0"));
        Assert.Equal(GameVersions.V0113, GameVersions.ResolveProcessDefault(" 0.113.0 "));
        Assert.Throws<ArgumentException>(() => GameVersions.ResolveProcessDefault("0.112.0"));
        // STS2SIM_GAME_VERSION (model/v0113-effects) is the second accepted name; a leading "v" is accepted
        Assert.Equal(GameVersions.V0111, GameVersions.ResolveProcessDefault(null, "v0.111.0"));
        Assert.Equal(GameVersions.V0111, GameVersions.ResolveProcessDefault("0.111.0", "0.111.0"));
        Assert.Equal(GameVersions.V0113, GameVersions.ResolveProcessDefault("", "0.113.0"));
        Assert.Throws<ArgumentException>(() => GameVersions.ResolveProcessDefault("0.111.0", "0.113.0"));
        Assert.Throws<ArgumentException>(() => GameVersions.ResolveProcessDefault(null, "0.112.0"));
        using (GameVersions.Use(GameVersions.V0111))
        {
            Assert.Equal(GameVersions.V0111, GameVersions.Current, "a Use scope still wins over the process default");
        }
    }

    public static void Test_V0113_RunConfigCanonicalUnchangedOnV0111()
    {
        static byte[] Bytes(RunConfig c)
        {
            var w = new CanonicalWriter();
            c.WriteCanonical(w);
            return w.ToArray();
        }
        // a config built under the v0.111.0 rules scope (old corpora) writes the v0.111.0 bytes
        RunConfig baseline;
        using (GameVersions.Use(GameVersions.V0111))
        {
            baseline = new RunConfig("SEED", "SILENT", 10);
        }
        var old = new RunConfig("SEED", "SILENT", 10) { GameVersion = GameVersions.V0111 };
        var updated = new RunConfig("SEED", "SILENT", 10) { GameVersion = GameVersions.V0113 };
        Assert.SequenceEqual(Bytes(baseline), Bytes(old));
        Assert.False(Bytes(old).AsSpan().SequenceEqual(Bytes(updated)), "the v0.113.0 config hashes apart from v0.111.0");
    }

    // ---------------------------------------------------------------------------------------------- seeding

    private static List<int> ManualShuffle(List<int> list, Rng rng)
    {
        int num = list.Count;
        while (num > 1)
        {
            num--;
            int j = rng.NextInt(num + 1);
            (list[j], list[num]) = (list[num], list[j]);
        }
        return list;
    }

    public static void Test_V0113_UnstableShuffleReseedsFromOneDraw()
    {
        // v0.113.0 Extensions/ListExtensions.cs:21-37: rng2 = new Rng(rng.NextUnsignedLong()); the swaps draw from rng2.
        var rng = new Rng(4242UL) { ReseededShuffle = true };
        var reference = new Rng(4242UL);
        var expected = ManualShuffle(Enumerable.Range(0, 10).ToList(), new Rng(reference.NextUnsignedLong()));
        var actual = Enumerable.Range(0, 10).ToList().UnstableShuffle(rng);
        Assert.SequenceEqual(expected, actual);
        Assert.Equal(1, rng.Counter, "one draw from the caller's RNG");
        Assert.Equal(reference.ToSnapshot(), rng.ToSnapshot());

        var single = new Rng(7UL) { ReseededShuffle = true };
        new List<int> { 1 }.UnstableShuffle(single);
        Assert.Equal(1, single.Counter, "the seed is drawn even for one element");
    }

    public static void Test_V0113_UnstableShuffleV0111Unchanged()
    {
        var rng = new Rng(4242UL) { ReseededShuffle = false };
        var expected = ManualShuffle(Enumerable.Range(0, 10).ToList(), new Rng(4242UL));
        var actual = Enumerable.Range(0, 10).ToList().UnstableShuffle(rng);
        Assert.SequenceEqual(expected, actual);
        Assert.Equal(9, rng.Counter);
        Assert.True(rng.DeepClone().ReseededShuffle == rng.ReseededShuffle);
        var flagged = new Rng(1UL) { ReseededShuffle = true };
        Assert.True(flagged.DeepClone().ReseededShuffle, "DeepClone keeps the shuffle scheme");
    }

    public static void Test_V0113_PlayerRngSetNonCombatGenerationStream()
    {
        var set = new PlayerRngSet(777UL).ApplyGameVersion(GameVersions.V0113);
        Assert.Equal(4, set.ActiveStreamCount);
        Assert.Equal(4, set.ToSnapshot().Rngs.Count);
        ulong hash = DeterministicHash.GetDeterministicHashCode("non_combat_generation");
        Assert.Equal(new Rng(777UL + hash).ToSnapshot(), set.NonCombatGeneration.ToSnapshot());
        Assert.True(set.Rewards.ReseededShuffle);
        Assert.Equal(4, set.DeepClone().ActiveStreamCount);

        var old = new PlayerRngSet(777UL).ApplyGameVersion(GameVersions.V0111);
        Assert.Equal(PlayerRngSet.V0111StreamCount, old.ActiveStreamCount);
        Assert.Equal(3, old.ToSnapshot().Rngs.Count);
        Assert.False(old.Rewards.ReseededShuffle);

        // v0.113.0 Random/PlayerRngSet.cs:99-106: a save without the new stream gets it created from the seed.
        var restored = PlayerRngSet.FromSnapshot(old.ToSnapshot());
        Assert.Equal(new Rng(777UL + hash).ToSnapshot(), restored.NonCombatGeneration.ToSnapshot());
    }

    public static void Test_V0113_NewRunAppliesVersionToEveryRng()
    {
        var rs = RunLoop.CreateForNewRun(new RunConfig("V0113SEED", "SILENT", 10) { GameVersion = GameVersions.V0113 });
        Assert.True(rs.IsV0113);
        for (int i = 0; i < RunRngSet.StreamCount; i++)
        {
            Assert.True(rs.Rng.Get((RunRngType)i).ReseededShuffle, ((RunRngType)i).ToString());
        }
        Assert.Equal(4, rs.Players[0].PlayerRng!.ActiveStreamCount);
        Assert.True(rs.NewRng(1UL).ReseededShuffle);

        var old = RunLoop.CreateForNewRun(new RunConfig("V0113SEED", "SILENT", 10) { GameVersion = GameVersions.V0111 });
        Assert.False(old.IsV0113);
        Assert.False(old.Rng.Shuffle.ReseededShuffle);
        Assert.Equal(3, old.Players[0].PlayerRng!.ActiveStreamCount);
    }

    // ---------------------------------------------------------------------------------------------- save schema 21

    public static void Test_V0113_SaveSchema21()
    {
        Assert.True(SavedRun.IsSupportedSchema(20));
        Assert.True(SavedRun.IsSupportedSchema(21));
        Assert.False(SavedRun.IsSupportedSchema(22));
        Assert.Equal(GameVersions.V0113, SavedRun.GameVersionForSchema(21));
        Assert.Equal(GameVersions.V0111, SavedRun.GameVersionForSchema(20));
        Assert.Equal(21, SavedRun.SchemaVersionFor(GameVersions.V0113));
        Assert.Equal(20, SavedRun.SchemaVersionFor(GameVersions.V0111));

        // SerializableRunV20ToV21: a custom run becomes game_mode standard + is_custom_game true; the importer rejects it.
        var custom = RunSaveReader.Read("""{"schema_version":21,"game_mode":"standard","is_custom_game":true,"players":[]}""");
        Assert.True(custom.IsCustomGame);
        var reasons = RunImporter.CheckSupported(custom, ImportOptions.Default);
        Assert.True(reasons.Contains("custom games are not supported"), string.Join("; ", reasons));
        var plain = RunSaveReader.Read("""{"schema_version":21,"game_mode":"standard","players":[]}""");
        Assert.False(plain.IsCustomGame);
        Assert.False(RunImporter.CheckSupported(plain, ImportOptions.Default).Any(r => r.StartsWith("schema_version", StringComparison.Ordinal)));
    }

    // ---------------------------------------------------------------------------------------------- map generation

    private static StandardActMap BuildMap(ulong runSeed, bool v0113)
    {
        var rng = new Rng(runSeed, "act_2_map") { ReseededShuffle = v0113 };
        int rests = rng.NextGaussianInt(7, 1, 6, 7);
        int unknowns = MapPointTypeCounts.StandardRandomUnknownCount(rng);
        var counts = StandardActMap.WithAscensionElites(new MapPointTypeCounts(unknowns, rests), 10);
        return new StandardActMap(rng, 15, counts, shouldReplaceTreasureWithElites: false, v0113Rules: v0113);
    }

    public static void Test_V0113_MapRestSitesFromRow5ElitesFromRow6()
    {
        bool sawRow5RestOnV0113 = false;
        for (ulong seed = 1; seed <= 50; seed++)
        {
            var updated = BuildMap(seed, v0113: true);
            foreach (var p in updated.GetAllMapPoints())
            {
                if (p.PointType == MapPointType.RestSite && p.coord.row < 15 - 2)
                {
                    Assert.True(p.coord.row >= 5, $"seed {seed}: v0.113.0 rest site at row {p.coord.row}");
                    sawRow5RestOnV0113 |= p.coord.row == 5;
                }
                if (p.PointType == MapPointType.Elite)
                {
                    Assert.True(p.coord.row >= 6, $"seed {seed}: v0.113.0 elite at row {p.coord.row}");
                }
            }
            var old = BuildMap(seed, v0113: false);
            foreach (var p in old.GetAllMapPoints())
            {
                if (p.PointType is MapPointType.RestSite or MapPointType.Elite && p.coord.row < 15 - 2)
                {
                    Assert.True(p.coord.row >= 6, $"seed {seed}: v0.111.0 {p.PointType} at row {p.coord.row}");
                }
            }
        }
        Assert.True(sawRow5RestOnV0113, "v0.113.0 places rest sites on row 5 for some seeds");
    }

    public static void Test_V0113_NextValidPointTypeKeepsQueueOrder()
    {
        var queue = new Queue<MapPointType>(new[] { MapPointType.RestSite, MapPointType.Shop, MapPointType.Elite, MapPointType.Unknown });
        MapPointType taken = MapPointTypeRules.TakeFirstValidV0113(queue, _ => false, t => t == MapPointType.Elite || t == MapPointType.Unknown);
        Assert.Equal(MapPointType.Elite, taken);
        Assert.SequenceEqual(new[] { MapPointType.RestSite, MapPointType.Shop, MapPointType.Unknown }, queue);
        MapPointType none = MapPointTypeRules.TakeFirstValidV0113(queue, _ => false, _ => false);
        Assert.Equal(MapPointType.Unassigned, none);
        Assert.Equal(3, queue.Count, "nothing taken leaves the queue as it was");
        Assert.Equal(MapPointType.RestSite, MapPointTypeRules.TakeFirstValidV0113(queue, t => t == MapPointType.RestSite, _ => false));
    }

    // ---------------------------------------------------------------------------------------------- shop

    public static void Test_V0113_MerchantDrawsFromShopsOnly()
    {
        foreach (var version in GameVersions.Known)
        {
            var rs = RunLoop.CreateForNewRun(new RunConfig("SHOPSEED", "SILENT", 10) { GameVersion = version });
            var player = rs.Players[0];
            int rewardsBefore = player.PlayerRng!.Rewards.Counter;
            int shopsBefore = player.PlayerRng.Shops.Counter;
            var inventory = MerchantInventory.CreateForNormalMerchant(rs, player);
            Assert.Equal(5, inventory.CharacterCardEntries.Count);
            Assert.Equal(2, inventory.ColorlessCardEntries.Count);
            Assert.Equal(3, inventory.RelicEntries.Count);
            Assert.Equal(3, inventory.PotionEntries.Count);
            Assert.Equal(1, inventory.CharacterCardEntries.Count(e => e.IsOnSale), version);
            var cards = inventory.CardEntries.Select(e => e.CreationResult!.Card.Id).ToList();
            Assert.Equal(cards.Count, cards.Distinct(StringComparer.Ordinal).Count(), $"{version}: no card twice in one shop");
            int rewardsDrawn = player.PlayerRng.Rewards.Counter - rewardsBefore;
            Assert.True(player.PlayerRng.Shops.Counter > shopsBefore, version);
            if (GameVersions.IsV0113(version))
            {
                // v0.113.0: card rarity, card upgrade and relic rarity rolls all moved to PlayerRng.Shops.
                Assert.Equal(0, rewardsDrawn, "v0.113.0 shops leave the Rewards stream alone");
            }
            else
            {
                // v0.111.0: 7 card rarity/upgrade pairs (5 typed cards roll rarity) + 2 relic rarity rolls on Rewards.
                Assert.True(rewardsDrawn >= 9, $"v0.111.0 shops draw from Rewards ({rewardsDrawn})");
            }
        }
    }

    // ---------------------------------------------------------------------------------------------- combat kernel

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_TEST_MONSTER")
        {
        }

        public override int MinInitialHp(CombatState cs) => 50;

        public override int MaxInitialHp(CombatState cs) => 50;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    private static CombatState DebuffCombat(string version)
    {
        var player = new PlayerState(0, "SILENT", 70, 70, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(new Rng(12345UL)), 10);
        rs.Config = new RunConfig("DEBUFF", "SILENT", 10) { GameVersion = version };
        var cs = new CombatState(rs, player, "PIPELINE_TEST") { IsInProgress = true };
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble(), 50, 50, null, null));
        return cs;
    }

    public static void Test_V0113_PlayerDebuffSkipsTickOnlyOnEnemyTurn()
    {
        // v0.113.0 Commands/PowerCmd.cs:476: SkipNextDurationTick only when the debuff lands during the enemy turn.
        var updated = DebuffCombat(GameVersions.V0113);
        updated.CurrentSide = CombatSide.Player;
        var ownTurn = PowerCmd.Apply<WeakPower>(updated, updated.Player, 2m, updated.Monsters[0], null)!;
        Assert.False(ownTurn.SkipNextDurationTick, "v0.113.0: a debuff on the player's own turn ticks at its end");
        updated.CurrentSide = CombatSide.Enemy;
        var enemyTurn = PowerCmd.Apply<FrailPower>(updated, updated.Player, 2m, updated.Monsters[0], null)!;
        Assert.True(enemyTurn.SkipNextDurationTick, "v0.113.0: a debuff during the enemy turn skips one tick");

        var old = DebuffCombat(GameVersions.V0111);
        old.CurrentSide = CombatSide.Player;
        var oldOwnTurn = PowerCmd.Apply<WeakPower>(old, old.Player, 2m, old.Monsters[0], null)!;
        Assert.True(oldOwnTurn.SkipNextDurationTick, "v0.111.0: every debuff on the player skips one tick");
    }
}

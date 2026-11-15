using System.Text;
using Sts2Sim.Core;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

/// <summary>
/// Inputs v3, the forecast buffers (enemy_forecast 46, enemy_forecast_x 47; ObservationEncoder.Forecast.cs): the rows
/// are written exactly from MoveForecast.Compute, encoding is pure, the rows do not move under a determinized clone
/// (draw-pile reshuffle, every RNG reseeded), and buffers 0-45 are byte-identical to the skeleton's.
/// </summary>
public static partial class VecEncoderTests
{
    public static void Test_V3Forecast_EncoderMatchesWalker()
    {
        using var nb = new NativeBuffers(1);
        using var nb2 = new NativeBuffers(1);
        int fw = Schema.ForecastSteps * Caps.EnemyIntents * Schema.ForecastIntentFields.Length;
        int stepW = Caps.EnemyIntents * Schema.ForecastIntentFields.Length;
        int iw = Schema.ForecastIntentFields.Length;
        int xw = Schema.EnemyForecastXFields.Length;
        int states = 0, rows = 0, known1 = 0, known2 = 0, zeroRows = 0, visits = 0, reshuffled = 0, outOfCombat = 0;
        var targets = new CreatureState[1];
        Playouts(60, 1500, 71, heal: true, sim =>
        {
            if (visits++ % 2 != 0)
            {
                return true;
            }
            ulong before = sim.StateHash();
            EncodeInto(sim, nb, out _);
            Assert.Equal(before, sim.StateHash(), "encoding leaves the canonical state bytes unchanged");
            var f = nb.All<int>(Buf.EnemyForecast);
            var x = nb.All<int>(Buf.EnemyForecastX);
            if (sim.HasPendingChoice || sim.State.Combat is not { IsInProgress: true } cs)
            {
                if (sim.State.Combat is not { IsInProgress: true })
                {
                    Assert.True(f.ToArray().All(v => v == 0) && x.ToArray().All(v => v == 0), "out of combat both forecast buffers are zero");
                    outOfCombat++;
                }
                return true;
            }
            states++;
            targets[0] = cs.Player;
            for (int j = 0; j < Caps.Enemies; j++)
            {
                var fr = f.Slice(j * fw, fw);
                var xr = x.Slice(j * xw, xw);
                var m = j < cs.Monsters.Count ? cs.Monsters[j] : null;
                if (m == null || !m.IsEnemy || !m.IsAlive || !MoveForecast.Compute(cs, m, out var r))
                {
                    Assert.True(fr.ToArray().All(v => v == 0) && xr.ToArray().All(v => v == 0), $"row {j}: absent / dead / AI-less enemy rows are zero");
                    zeroRows++;
                    continue;
                }
                rows++;
                Assert.Equal(r.Known1 ? 1 : 0, xr[EfxCol.Known1], "known_1");
                Assert.Equal(r.Known2 ? 1 : 0, xr[EfxCol.Known2], "known_2");
                Assert.True(xr[EfxCol.Known2] == 0 || xr[EfxCol.Known1] == 1, "known_2 implies known_1");
                Assert.Equal(r.MovesDone, xr[EfxCol.MovesDone], "moves_done");
                Assert.Equal(r.MovesDone, cs.History.MonsterPerformedMoveEntries.Count(e => e.Stamp.ActorId == m.CombatId), "moves_done = history entries of this enemy");
                Assert.Equal(r.CycleLen, xr[EfxCol.CycleLen], "cycle_len");
                Assert.True(r.CycleLen is >= 0 and <= MoveForecast.MaxWalk, "cycle_len range");
                known1 += r.Known1 ? 1 : 0;
                known2 += r.Known2 ? 1 : 0;
                for (int k = 0; k < 2; k++)
                {
                    var intents = k == 0 ? r.Intents1 : r.Intents2;
                    int n = intents == null ? 0 : Math.Min(intents.Count, Caps.EnemyIntents);
                    Assert.Equal(n, xr[k == 0 ? EfxCol.IntentN1 : EfxCol.IntentN2], $"intent_n_{k + 1}");
                    var step = fr.Slice(k * stepW, stepW);
                    for (int i = 0; i < Caps.EnemyIntents; i++)
                    {
                        var it = step.Slice(i * iw, iw);
                        if (i >= n)
                        {
                            Assert.True(it.ToArray().All(v => v == 0), "rows past intent_n are zero");
                            continue;
                        }
                        var v = PlayerView.Intent(cs, m, intents![i], targets);
                        Assert.SequenceEqual(new[] { (int)v.Type, v.Damage ?? 0, v.Times ?? 0, v.CardCount ?? 0 }, it.ToArray(), $"step {k + 1} intent {i}");
                    }
                }
            }
            // a draw-pile reshuffle (and every RNG reseeded): the forecast bytes stay
            if (states % 3 == 0)
            {
                var clone = sim.CloneDeterminized((ulong)visits * 0x9E3779B97F4A7C15UL + 11);
                EncodeInto(clone, nb2, out _);
                Assert.SequenceEqual(nb.AllBytes(Buf.EnemyForecast).ToArray(), nb2.AllBytes(Buf.EnemyForecast).ToArray(), "enemy_forecast under a reshuffle / reseed");
                Assert.SequenceEqual(nb.AllBytes(Buf.EnemyForecastX).ToArray(), nb2.AllBytes(Buf.EnemyForecastX).ToArray(), "enemy_forecast_x under a reshuffle / reseed");
                reshuffled++;
            }
            return states < 900;
        });
        targets[0] = null!;
        Console.WriteLine($"     forecast rows: {states} combat states, {rows} enemy rows ({known1} known_1, {known2} known_2), {zeroRows} zero rows, {reshuffled} reshuffled clones, {outOfCombat} out-of-combat states");
        Assert.True(states >= 500, $"only {states} combat states");
        Assert.True(known1 >= 100 && known2 >= 50, $"known_1 {known1}, known_2 {known2}");
    }

    /// <summary>
    /// Digest of buffers 0-45 (specs, then the bytes of every third decision point of 10 seeded random runs of the five
    /// non-Fool characters, v0.113.0 rules, Fool locked; the recipe of PreFoolBuffersDigest). Measured on the skeleton
    /// commit (v3/forecast 6eba63e = skeleton.patch on 509d552, no forecast code) with this test added temporarily (throwaway
    /// detached commit e543462, team server, 2026-11-15): 6dd710ec1b22a91b (2303 states, 1902 in combat); the same value with
    /// the forecast encoder (c008894). The forecast encoder must leave it unchanged.
    /// </summary>
    private const string ForecastOldBuffersDigest = "6dd710ec1b22a91b";

    public static void Test_V3Forecast_OldBuffersUnchanged()
    {
        using var foolLocked = UnlockProfile.UseFoolLocked();
        using var rules = GameVersions.Use(GameVersions.V0113);
        var digests = new List<ulong>();
        var spec = new StringBuilder();
        for (int k = 0; k < Buf.EnemyForecast; k++)
        {
            var b = Schema.Buffers[k];
            spec.Append(b.Name).Append('|').Append(b.DType).Append('|').Append(string.Join(",", b.Shape)).Append('|')
                .Append(b.Fields == null ? "-" : string.Join(",", b.Fields)).Append('\n');
        }
        digests.Add(DeterministicHash.XxHash64(Encoding.UTF8.GetBytes(spec.ToString())));
        using var nb = new NativeBuffers(1);
        int visits = 0, states = 0, combat = 0;
        Playouts(10, 700, 113, heal: true, sim =>
        {
            if (visits++ % 3 != 0)
            {
                return true;
            }
            EncodeInto(sim, nb, out var st);
            states++;
            combat += sim.State.Combat is { IsInProgress: true } ? 1 : 0;
            ulong h = (ulong)(int)st;
            for (int k = 0; k < Buf.EnemyForecast; k++)
            {
                if (Buf.Observation.Contains(k))
                {
                    h = h * 31 + DeterministicHash.XxHash64(nb.AllBytes(k));
                }
            }
            digests.Add(h);
            return true;
        });
        var bytes = new byte[digests.Count * 8];
        for (int i = 0; i < digests.Count; i++)
        {
            BitConverter.TryWriteBytes(bytes.AsSpan(i * 8), digests[i]);
        }
        string digest = DeterministicHash.XxHash64(bytes).ToString("x16");
        Console.WriteLine($"     buffers 0-45 ({GameVersions.Current}): {states} states ({combat} combat), digest {digest}");
        Assert.True(states > 1500 && combat > 500, $"{states} states, {combat} in combat");
        Assert.Equal(ForecastOldBuffersDigest, digest, "buffers 0-45 must stay byte-identical (forecast encoder added)");
    }
}

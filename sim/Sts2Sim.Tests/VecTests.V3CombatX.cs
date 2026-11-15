using System.Text;
using Sts2Sim.Core;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

/// <summary>
/// Inputs v3 (2026-11-15), owner X: the <c>combat_x</c> buffer through the encoder, the end-turn oracle statistic, and
/// the digest proving buffers 0-45 unchanged by the v3 append (<see cref="PreV3Digest"/>).
/// </summary>
public static partial class VecEncoderTests
{
    private const int PreV3BufferCount = 46;

    /// <summary>
    /// Digest of buffers 0-45 (their specs, then status + observation bytes of every third decision point of 10 seeded
    /// random runs of all six characters, the Fool included, v0.113.0 rules; same recipe as PreFoolBuffersDigest).
    /// Measured before any v3 encoder code: on train/fool-arms 509d552 (throwaway worktree, this digest code added
    /// temporarily) and on the v3 skeleton commit; both gave this value (2334 states, 1955 in combat; 2026-11-15, team
    /// server, owner X). Unchanged on v3/combatx with the combat_x encoder.
    /// </summary>
    private const string PreV3Digest = "0f0fa04f70d5c665";

    public static void Test_V3_PreExistingBuffersUnchanged()
    {
        using var rules = GameVersions.Use(GameVersions.V0113);
        Assert.Equal(PreV3Digest, PreV3BuffersDigest(), "buffers 0-45 must stay byte-identical with the v3 append");
    }

    private static string PreV3BuffersDigest()
    {
        var digests = new List<ulong>();
        var spec = new StringBuilder();
        for (int k = 0; k < PreV3BufferCount; k++)
        {
            var b = Schema.Buffers[k];
            spec.Append(b.Name).Append('|').Append(b.DType).Append('|').Append(string.Join(",", b.Shape)).Append('|')
                .Append(b.Fields == null ? "-" : string.Join(",", b.Fields)).Append('\n');
        }
        Assert.Equal("hand_calc", Schema.Buffers[PreV3BufferCount - 1].Name, "buffer 45 is the last pre-v3 buffer");
        digests.Add(DeterministicHash.XxHash64(Encoding.UTF8.GetBytes(spec.ToString())));
        string[] chars = { "IRONCLAD", "SILENT", "DEFECT", "REGENT", "NECROBINDER", Fool.CharacterId };
        using var nb = new NativeBuffers(1);
        int visits = 0, states = 0, combat = 0;
        for (int r = 0; r < 10; r++)
        {
            var rng = new System.Random(115 * 7919 + r);
            var sim = RunSim.NewRun(new RunConfig($"V3DIG-{r}", chars[r % chars.Length], r % 3 == 0 ? 10 : 0)
                { Content = ContentFilter.PortedOnly, Unlocks = UnlockProfile.AllIncludingFool });
            for (int step = 0; step < 700 && !sim.IsTerminal; step++)
            {
                if (!sim.HasPendingChoice && sim.State.Players[0] is { } p && p.CurrentHp > 0 && p.CurrentHp * 2 < p.MaxHp + 1)
                {
                    p.MaxHp = Math.Max(p.MaxHp, 200);
                    p.CurrentHp = p.MaxHp;
                }
                if (visits++ % 3 == 0)
                {
                    EncodeInto(sim, nb, out var st);
                    states++;
                    combat += sim.State.Combat is { IsInProgress: true } ? 1 : 0;
                    ulong h = (ulong)(int)st;
                    for (int k = 0; k < PreV3BufferCount; k++)
                    {
                        if (Buf.Observation.Contains(k))
                        {
                            h = h * 31 + DeterministicHash.XxHash64(nb.AllBytes(k));
                        }
                    }
                    digests.Add(h);
                }
                var legal = sim.LegalActions();
                if (legal.Count == 0)
                {
                    break;
                }
                try
                {
                    sim.Step(legal[rng.Next(legal.Count)]);
                }
                catch (Exception)
                {
                    break;
                }
            }
        }
        var bytes = new byte[digests.Count * 8];
        for (int i = 0; i < digests.Count; i++)
        {
            BitConverter.TryWriteBytes(bytes.AsSpan(i * 8), digests[i]);
        }
        string digest = DeterministicHash.XxHash64(bytes).ToString("x16");
        Console.WriteLine($"     pre-v3 buffers 0-45 ({GameVersions.Current}): {states} states ({combat} combat), digest {digest}");
        Assert.True(states > 1500 && combat > 500, $"{states} states, {combat} in combat");
        return digest;
    }

    private static int[] CombatXRow(NativeBuffers nb) => nb.All<int>(Buf.CombatX).ToArray();

    /// <summary>
    /// combat_x through the encoder on random play: written (valid = 1) exactly at player-side decisions of a live
    /// combat and equal to <see cref="EndTurnPreview"/> fed with the encoded incoming_damage; zero out of combat, on the
    /// enemy side (natural enemy-side prompts are counted; the side is also flipped by hand on sampled states) and for
    /// a dead player; encoding leaves the canonical state (StateHash) unchanged and is repeatable.
    /// </summary>
    public static void Test_V3CombatX_Encoder()
    {
        using var nb = new NativeBuffers(1);
        using var nb2 = new NativeBuffers(1);
        int visits = 0, written = 0, outOfCombat = 0, enemySideNatural = 0, enemySideForced = 0, deadPlayer = 0, nonZero = 0;
        Playouts(30, 1200, 48, heal: true, sim =>
        {
            if (visits++ % 3 != 0)
            {
                return true;
            }
            ulong before = sim.StateHash();
            EncodeInto(sim, nb, out _);
            Assert.Equal(before, sim.StateHash(), "encoding changed the canonical state");
            EncodeInto(sim, nb2, out _);
            Assert.True(CombatXRow(nb).SequenceEqual(CombatXRow(nb2)), "combat_x repeatable");
            var row = CombatXRow(nb);
            var cs = sim.State.Combat;
            bool live = cs is { IsInProgress: true } && sim.Phase == RunPhase.Combat;
            if (!live)
            {
                Assert.True(row.All(v => v == 0), $"combat_x zero out of combat (phase {sim.Phase})");
                outOfCombat++;
                return true;
            }
            if (cs!.CurrentSide != CombatSide.Player)
            {
                Assert.True(row.All(v => v == 0), "combat_x zero on the enemy side");
                enemySideNatural++;
                return true;
            }
            int incoming = nb.All<int>(Buf.GlobalI)[GI.IncomingDamage];
            Assert.True(EndTurnPreview.TryCompute(cs, incoming, out var r), "player side of a live combat");
            var expect = new[] { 1, r.EotBlockable, r.EotUnblockable, r.TurnStartHpLoss, r.HpAfterEot, r.HpAfterEnemyTurn, r.SourcesN };
            Assert.True(expect.SequenceEqual(row), $"combat_x = [{string.Join(",", row)}], preview [{string.Join(",", expect)}]");
            Assert.True(row[CxCol.HpAfterEnemyTurn] <= row[CxCol.HpAfterEot] && row[CxCol.HpAfterEot] <= cs.Player.CurrentHp, "monotone HP");
            written++;
            nonZero += row[CxCol.EotBlockable] + row[CxCol.EotUnblockable] + row[CxCol.TurnStartHpLoss] > 0 ? 1 : 0;
            if (written % 5 == 0)
            {
                // The enemy side and a dead player, by hand on the live state, restored right after.
                cs.CurrentSide = CombatSide.Enemy;
                EncodeInto(sim, nb2, out _);
                cs.CurrentSide = CombatSide.Player;
                Assert.True(CombatXRow(nb2).All(v => v == 0), "combat_x zero on the (forced) enemy side");
                enemySideForced++;
                int hp = cs.Player.CurrentHp;
                cs.Player.CurrentHp = 0;
                bool ok = EndTurnPreview.TryCompute(cs, incoming, out _);
                cs.Player.CurrentHp = hp;
                Assert.True(!ok, "a dead player gets no preview");
                deadPlayer++;
                Assert.Equal(before, sim.StateHash(), "state restored");
            }
            return written < 1500;
        });
        Console.WriteLine($"     combat_x encoder: {written} written ({nonZero} with an end-of-turn source), {outOfCombat} out of combat, "
            + $"{enemySideNatural} natural enemy-side states, {enemySideForced} forced enemy side, {deadPlayer} dead-player checks");
        Assert.True(written >= 500 && outOfCombat >= 100, $"{written} written, {outOfCombat} out of combat");
    }

    /// <summary>
    /// The end-turn oracle (a statistic; gate: >= 90 % exact on the attack-only subset): at random player-side combat
    /// decisions without a prompt, a clone ends the turn (prompts answered with the first option) and runs to the next
    /// player decision of the same combat; the HP it actually lost is compared with hp - hp_after_enemy_turn. Samples
    /// where the combat ended (victory) are skipped; a dead player counts as 0 HP. The attack-only subset: every live
    /// enemy's shown intents are all Attack.
    /// </summary>
    public static void Test_V3CombatX_OracleEndTurn()
    {
        using var nb = new NativeBuffers(1);
        int visits = 0, samples = 0, exact = 0, attackOnly = 0, attackOnlyExact = 0, skipped = 0, withSources = 0, withSourcesExact = 0;
        var under = new Dictionary<string, int>();
        var over = new Dictionary<string, int>();
        var shown = 0;
        Playouts(80, 1500, 4811, heal: true, sim =>
        {
            if (visits++ % 4 != 0 || sim.HasPendingChoice || sim.Phase != RunPhase.Combat || sim.State.Combat is not { IsInProgress: true } cs
                || cs.CurrentSide != CombatSide.Player)
            {
                return true;
            }
            var endTurn = RunAction.FromCombat(GameAction.EndTurn);
            if (!sim.LegalActions().Contains(endTurn))
            {
                return true;
            }
            EncodeInto(sim, nb, out _);
            var row = CombatXRow(nb);
            Assert.Equal(1, row[CxCol.Valid], "valid at a player decision");
            int hp = cs.Player.CurrentHp;
            int predictedLoss = hp - row[CxCol.HpAfterEnemyTurn];
            bool allAttack = true;
            foreach (var m in cs.Monsters)
            {
                if (!m.IsEnemy || !m.IsAlive)
                {
                    continue;
                }
                var move = m.HasAi ? m.Ai.NextMove : null;
                if (move == null || move.Intents.Count == 0 || move.Intents.Any(i => i.IntentType != IntentType.Attack))
                {
                    allAttack = false;
                }
            }
            var clone = sim.Clone();
            int round = cs.RoundNumber;
            clone.Step(endTurn);
            for (int guard = 0; guard < 200 && !clone.IsTerminal; guard++)
            {
                if (clone.Phase != RunPhase.Combat || clone.State.Combat is not { IsInProgress: true })
                {
                    break;
                }
                var legal = clone.LegalActions();
                if (!clone.HasPendingChoice && legal.Contains(endTurn))
                {
                    break;
                }
                clone.Step(legal[0]);
            }
            var player = clone.State.Players[0];
            bool died = clone.IsTerminal && player.CurrentHp <= 0;
            if (!died && (clone.Phase != RunPhase.Combat || clone.State.Combat is not { IsInProgress: true }))
            {
                skipped++;
                return samples < 600;
            }
            int actualLoss = hp - Math.Max(0, player.CurrentHp);
            samples++;
            bool ok = actualLoss == predictedLoss;
            exact += ok ? 1 : 0;
            bool hasSources = row[CxCol.EotSourcesN] > 0;
            withSources += hasSources ? 1 : 0;
            withSourcesExact += hasSources && ok ? 1 : 0;
            if (allAttack)
            {
                attackOnly++;
                attackOnlyExact += ok ? 1 : 0;
            }
            if (!ok)
            {
                string key = MismatchClass(cs, allAttack);
                var d = actualLoss > predictedLoss ? under : over;
                d[key] = d.GetValueOrDefault(key) + 1;
                if (shown++ < 25)
                {
                    Console.WriteLine($"       mismatch {sim.State.Players[0].CharacterId} floor {sim.State.TotalFloor} round {round}: predicted loss {predictedLoss} actual {actualLoss} "
                        + $"(combat_x [{string.Join(",", row)}], block {cs.Player.Block}, incoming {nb.All<int>(Buf.GlobalI)[GI.IncomingDamage]}) {key}");
                }
            }
            return samples < 600;
        });
        string Fmt(Dictionary<string, int> d) => string.Join("; ", d.OrderByDescending(kv => kv.Value).Take(12).Select(kv => $"{kv.Value}x {kv.Key}"));
        Console.WriteLine($"     combat_x oracle: {exact}/{samples} exact overall ({100.0 * exact / Math.Max(1, samples):F1} %), "
            + $"attack-only {attackOnlyExact}/{attackOnly} ({100.0 * attackOnlyExact / Math.Max(1, attackOnly):F1} %), "
            + $"with an end-of-turn source {withSourcesExact}/{withSources}; {skipped} skipped (combat ended)");
        Console.WriteLine($"     lost MORE than predicted: {Fmt(under)}");
        Console.WriteLine($"     lost LESS than predicted: {Fmt(over)}");
        Assert.True(samples >= 200 && attackOnly >= 50, $"{samples} samples, {attackOnly} attack-only");
        Assert.True(attackOnlyExact * 10 >= attackOnly * 9, $"attack-only exact {attackOnlyExact}/{attackOnly} < 90 %");
    }

    // A coarse label for a mismatch: the enemies' intent types and the player's / enemies' powers that matter.
    private static string MismatchClass(CombatState cs, bool allAttack)
    {
        var parts = new SortedSet<string>(StringComparer.Ordinal);
        foreach (var m in cs.Monsters)
        {
            if (!m.IsEnemy || !m.IsAlive)
            {
                continue;
            }
            if (m.HasAi && m.Ai.NextMove is { } move)
            {
                foreach (var i in move.Intents)
                {
                    if (i.IntentType != IntentType.Attack)
                    {
                        parts.Add("intent:" + i.IntentType);
                    }
                }
            }
        }
        foreach (var p in cs.Player.Powers)
        {
            parts.Add("pp:" + p.Id);
        }
        if (cs.Player.OrbQueue.Orbs.Count > 0)
        {
            parts.Add("orbs");
        }
        return (allAttack ? "[attack-only] " : "") + string.Join(" ", parts);
    }
}

using System.Text;
using Sts2Sim.Core;
using Sts2Sim.Core.Random;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

/// <summary>
/// The Fool observation append (v0.113.0): the pre-existing buffers are byte-identical for non-Fool play.
/// </summary>
public static partial class VecEncoderTests
{
    /// <summary>The 43 buffers that existed before the Fool append (schema order, buffers 0-42).</summary>
    private static readonly string[] PreFoolBuffers =
    {
        "global_i", "global_f", "hand", "hand_f", "hand_dmg", "deck", "draw_counts", "discard_counts", "exhaust_counts",
        "relics", "potions", "powers_player", "orbs", "enemies", "enemy_intents", "enemy_powers", "allies", "ally_powers",
        "map_nodes", "rewards", "card_reward", "card_reward_alts", "shop", "rest", "event_options", "prompt_options",
        "cand", "cand_n", "reward", "terminated", "truncated", "status", "episode", "aux", "last_episode",
        "global_x", "hand_x", "draw_marked", "discard_order", "exhaust_order", "event_option_values", "reward_choices",
        "map_routes",
    };

    /// <summary>
    /// Digest of <see cref="PreFoolBuffers"/> (their specs, then the observation bytes of every third decision point of
    /// 10 seeded random runs of the five non-Fool characters), measured on fool/base 674ab7b before the Fool append.
    /// </summary>
    private const string PreFoolDigest = "9b554f1ffd9002e2";

    public static void Test_VecFool_PreExistingBuffersUnchangedForNonFoolPlay()
    {
        var digests = new List<ulong>();
        var spec = new StringBuilder();
        for (int k = 0; k < PreFoolBuffers.Length; k++)
        {
            var b = Schema.Buffers[k];
            Assert.Equal(PreFoolBuffers[k], b.Name, $"buffer {k} keeps its index");
            spec.Append(b.Name).Append('|').Append(b.DType).Append('|').Append(string.Join(",", b.Shape)).Append('|')
                .Append(b.Fields == null ? "-" : string.Join(",", b.Fields)).Append('\n');
        }
        digests.Add(DeterministicHash.XxHash64(Encoding.UTF8.GetBytes(spec.ToString())));
        using var nb = new NativeBuffers(1);
        int visits = 0;
        int states = 0;
        int combat = 0;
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
            for (int k = 0; k < PreFoolBuffers.Length; k++)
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
        Console.WriteLine($"     pre-Fool buffers: {states} states ({combat} combat), digest {digest}");
        Assert.True(states > 1500 && combat > 500, $"{states} states, {combat} in combat");
        Assert.Equal(PreFoolDigest, digest, "the 43 pre-existing buffers must stay byte-identical for non-Fool play");
    }
}

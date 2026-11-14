using System.Runtime.InteropServices;
using Sts2Sim.Core.State;

namespace Sts2Sim.Vec;

/// <summary>
/// Debug-only entry point (not a §D5 export, not in <see cref="Exports.ExportNames"/>): the canonical bytes behind
/// <c>sts2vec_state_hash</c> of one slot, for tools that need to see WHAT differs when two builds disagree on a state
/// hash (scripts/analysis/sim_step_trace.py --canonical resolves it through hostfxr as
/// "Sts2Sim.Vec.DebugCanonical, Sts2Sim.Vec" / "Write"). The file is self-contained so that it can be dropped into an
/// older checkout (a baseline build) unchanged.
/// </summary>
public static unsafe class DebugCanonical
{
    [ThreadStatic] private static CanonicalWriter? _w;

    /// <summary>Writes slot <paramref name="slot"/>'s canonical state into buf (up to cap bytes); returns the full length
    /// (call again with a larger buffer when it exceeds cap), 0 when the slot holds no run, -1 on error.</summary>
    [UnmanagedCallersOnly]
    public static int Write(long h, int slot, byte* buf, int cap)
    {
        try
        {
            var env = Exports.EnvOf(h);
            if (env == null || slot < 0 || slot >= env.NumEnvs)
            {
                return -1;
            }
            var sim = env.Slots[slot].Sim;
            if (sim == null)
            {
                return 0;
            }
            var w = _w ??= new CanonicalWriter();
            w.Reset();
            lock (env)
            {
                sim.WriteCanonical(w);
            }
            var span = w.WrittenSpan;
            if (buf != null && cap > 0)
            {
                span[..Math.Min(cap, span.Length)].CopyTo(new Span<byte>(buf, cap));
            }
            return span.Length;
        }
        catch
        {
            return -1;
        }
    }
}

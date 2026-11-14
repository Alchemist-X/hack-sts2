namespace Sts2Sim.Core.Run;

/// <summary>
/// v0.113.0 AncientEventModel.cs:352-430: <c>AllowedOptions</c>, <c>TryChooseRandomAllowedOption</c> and
/// <c>GetOptionsFromThreePools</c>. Ancient relic options are filtered by <see cref="RelicModel.IsAllowed"/> (an option
/// without a relic model is allowed, as <c>o.Relic?.IsAllowed(..) ?? true</c>); a pool with no allowed option is backfilled
/// from the leftover options of all three pools. Kept beside the ancients until the kernel's AncientEventModel carries them.
/// </summary>
internal static class AncientOptionPools
{
    /// <summary>v0.111.0 has no filter (no IsAllowed test in Models/AncientEventModel.cs or any ancient of the v0.111.0
    /// decompile): every option is kept, in order.</summary>
    public static List<EventOption> AllowedOptions(RunState rs, IEnumerable<EventOption> options)
        => rs.IsV0113 ? options.Where(o => o.Relic?.IsAllowed(rs) ?? true).ToList() : options.ToList();

    private static EventOption? TryChooseRandomAllowedOption(RunState rs, Rng rng, IEnumerable<EventOption> options)
    {
        var allowed = AllowedOptions(rs, options);
        return allowed.Count != 0 ? rng.NextItem((IEnumerable<EventOption>)allowed) : null;
    }

    public static List<EventOption> GetOptionsFromThreePools(RunState rs, Rng rng, List<EventOption> pool1, List<EventOption> pool2, List<EventOption> pool3)
    {
        if (!rs.IsV0113)
        {
            // v0.111.0 (Models.Events/Orobas.cs, Pael.cs, Tezcatara.cs of the v0.111.0 decompile): one NextItem per pool, in pool
            // order, no filter and no backfill. Pael drew pool 1 before building pools 2 and 3; building them draws nothing from
            // the event RNG and creates no model the draw could see, so drawing afterwards gives the same three options.
            return new List<EventOption> { rng.NextItem((IEnumerable<EventOption>)pool1)!, rng.NextItem((IEnumerable<EventOption>)pool2)!, rng.NextItem((IEnumerable<EventOption>)pool3)! };
        }
        var result = new List<EventOption>();
        var first = TryChooseRandomAllowedOption(rs, rng, pool1);
        var second = TryChooseRandomAllowedOption(rs, rng, pool2);
        var third = TryChooseRandomAllowedOption(rs, rng, pool3);
        if (first != null)
        {
            result.Add(first);
        }
        if (second != null)
        {
            result.Add(second);
        }
        if (third != null)
        {
            result.Add(third);
        }
        if (result.Count < 3)
        {
            var rest = new List<EventOption>(pool1.Count + pool2.Count + pool3.Count);
            rest.AddRange(pool1);
            rest.AddRange(pool2);
            rest.AddRange(pool3);
            foreach (var option in result)
            {
                rest.Remove(option);
            }
            while (result.Count < 3)
            {
                var extra = TryChooseRandomAllowedOption(rs, rng, rest);
                if (extra == null)
                {
                    break;
                }
                result.Add(extra);
                rest.Remove(extra);
            }
        }
        return result;
    }
}

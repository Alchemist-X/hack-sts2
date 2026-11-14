namespace Sts2Sim.Core.Run;

public sealed class Vakuu : AncientEventModel
{
    public const string EventId = "VAKUU";

    public static readonly IReadOnlyList<string> Pool1Ids = new[] { "BLOOD_SOAKED_ROSE", "WHISPERING_EARRING", "FIDDLE" };

    public static readonly IReadOnlyList<string> Pool2Ids = new[] { "PRESERVED_FOG", "SERE_TALON", "DISTINGUISHED_CAPE" };

    public static readonly IReadOnlyList<string> Pool3Ids = new[] { "CHOICES_PARADOX", "MUSIC_BOX", "LORDS_PARASOL", "JEWELED_MASK" };

    public override string Id => EventId;

    private List<EventOption> Pool(IReadOnlyList<string> ids)
    {
        var list = new List<EventOption>(ids.Count);
        for (int i = 0; i < ids.Count; i++)
        {
            list.Add(AncientRelicOption(ids[i]));
        }
        return list;
    }

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs)
    {
        var rng = Rng ?? throw new InvalidOperationException("Vakuu has no rng.");
        var pool1 = Pool(Pool1Ids);
        var pool2 = Pool(Pool2Ids);
        var pool3 = Pool(Pool3Ids);
        // v0.113.0 Vakuu.cs GenerateInitialOptions: GetOptionsFromThreePools (was: shuffle each pool, take the heads).
        return AncientOptionPools.GetOptionsFromThreePools(rs, rng, pool1, pool2, pool3);
    }
}

namespace Sts2Sim.Core.Run;

public sealed class MapPointTypeCounts
{
    public const int BaseEliteCount = 5;

    public MapPointTypeCounts(int unknownCount, int restCount)
    {
        NumOfUnknowns = unknownCount;
        NumOfRests = restCount;
    }

    public MapPointTypeCounts(ActMap existingMap, bool? v0113 = null)
    {
        bool v0113Rules = v0113 ?? GameVersions.CurrentIsV0113;
        // v0.113.0 Map/MapPointTypeCounts.cs:70 counts only points that CanBeModified.
        MapPoint[] array = v0113Rules
            ? existingMap.GetAllMapPoints().Where(p => p.CanBeModified).ToArray()
            : existingMap.GetAllMapPoints().ToArray();
        NumOfUnknowns = array.Count(p => p.PointType == MapPointType.Unknown);
        NumOfRests = array.Count(p => p.PointType == MapPointType.RestSite);
    }

    public HashSet<MapPointType> PointTypesThatIgnoreRules { get; init; } = new();

    public int NumOfElites { get; set; } = BaseEliteCount;

    public int NumOfShops { get; set; } = 3;

    public int NumOfUnknowns { get; set; }

    public int NumOfRests { get; set; }

    public bool ShouldIgnoreMapPointRulesForMapPointType(MapPointType pointType) => PointTypesThatIgnoreRules.Contains(pointType);

    public static int EliteCountFor(int ascension)
        => (int)Math.Round((double)(5f * (ascension >= (int)AscensionLevel.SwarmingElites ? 1.6f : 1f)));

    public static int StandardRandomUnknownCount(Rng rng) => rng.NextGaussianInt(12, 1, 10, 14);
}

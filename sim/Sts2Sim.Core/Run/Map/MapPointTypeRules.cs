namespace Sts2Sim.Core.Run;

internal static class MapPointTypeRules
{
    private static readonly HashSet<MapPointType> LowerMapPointRestrictions = new() { MapPointType.RestSite, MapPointType.Elite };

    // v0.113.0 Map/StandardActMap.cs:30-34 (SpoilsActMap.cs:28-32): rest sites from row 5, elites from row 6 (v0.111.0: both from 6).
    private static readonly Dictionary<MapPointType, int> LowestRowByPointType = new()
    {
        [MapPointType.RestSite] = 5,
        [MapPointType.Elite] = 6
    };

    private static readonly HashSet<MapPointType> UpperMapPointRestrictions = new() { MapPointType.RestSite };

    private static readonly HashSet<MapPointType> ParentMapPointRestrictions = new() { MapPointType.Elite, MapPointType.RestSite, MapPointType.Treasure, MapPointType.Shop };

    private static readonly HashSet<MapPointType> ChildMapPointRestrictions = new() { MapPointType.Elite, MapPointType.RestSite, MapPointType.Treasure, MapPointType.Shop };

    private static readonly HashSet<MapPointType> SiblingPointTypeRestrictions = new() { MapPointType.RestSite, MapPointType.Monster, MapPointType.Unknown, MapPointType.Elite, MapPointType.Shop };

    public static bool IsValidPointType(int mapLength, MapPointType pointType, MapPoint mapPoint, bool? v0113 = null)
    {
        bool v0113Rules = v0113 ?? GameVersions.CurrentIsV0113;
        if (!IsValidForUpper(mapLength, pointType, mapPoint))
        {
            return false;
        }
        if (!(v0113Rules ? IsValidForLowerV0113(pointType, mapPoint) : IsValidForLower(pointType, mapPoint)))
        {
            return false;
        }
        if (!IsValidWithParents(pointType, mapPoint))
        {
            return false;
        }
        if (!IsValidWithChildren(pointType, mapPoint))
        {
            return false;
        }
        if (!IsValidWithSiblings(pointType, mapPoint))
        {
            return false;
        }
        return true;
    }

    private static bool IsValidForLower(MapPointType pointType, MapPoint mapPoint)
    {
        if (mapPoint.coord.row < 6)
        {
            return !LowerMapPointRestrictions.Contains(pointType);
        }
        return true;
    }

    private static bool IsValidForLowerV0113(MapPointType pointType, MapPoint mapPoint)
    {
        // v0.113.0 Map/StandardActMap.cs:480-488.
        if (LowestRowByPointType.TryGetValue(pointType, out int lowest))
        {
            return mapPoint.coord.row >= lowest;
        }
        return true;
    }

    /// <summary>
    /// v0.113.0 <c>GetNextValidPointType</c> (Map/StandardActMap.cs:432-454, SpoilsActMap.cs:475-497): the first type in
    /// queue order that ignores the rules or is valid is taken out; the others keep their order. v0.111.0 rotated rejected
    /// types to the back of the queue (StandardActMap.cs:428-444).
    /// </summary>
    public static MapPointType TakeFirstValidV0113(Queue<MapPointType> pointTypesQueue, Func<MapPointType, bool> ignoresRules, Func<MapPointType, bool> isValid)
    {
        MapPointType[] array = pointTypesQueue.ToArray();
        for (int i = 0; i < array.Length; i++)
        {
            MapPointType mapPointType = array[i];
            if (!ignoresRules(mapPointType) && !isValid(mapPointType))
            {
                continue;
            }
            pointTypesQueue.Clear();
            for (int j = 0; j < array.Length; j++)
            {
                if (j != i)
                {
                    pointTypesQueue.Enqueue(array[j]);
                }
            }
            return mapPointType;
        }
        return MapPointType.Unassigned;
    }

    private static bool IsValidForUpper(int mapLength, MapPointType pointType, MapPoint mapPoint)
    {
        if (mapPoint.coord.row >= mapLength - 3)
        {
            return !UpperMapPointRestrictions.Contains(pointType);
        }
        return true;
    }

    private static bool IsValidWithParents(MapPointType pointType, MapPoint mapPoint)
    {
        if (ParentMapPointRestrictions.Contains(pointType))
        {
            return !mapPoint.parents.Concat(mapPoint.Children).Any(p => pointType == p.PointType);
        }
        return true;
    }

    private static bool IsValidWithChildren(MapPointType pointType, MapPoint mapPoint)
    {
        if (ChildMapPointRestrictions.Contains(pointType))
        {
            return !mapPoint.Children.Any(p => pointType == p.PointType);
        }
        return true;
    }

    private static bool IsValidWithSiblings(MapPointType pointType, MapPoint mapPoint)
    {
        if (SiblingPointTypeRestrictions.Contains(pointType))
        {
            return !GetSiblings(mapPoint).Any(p => pointType == p.PointType);
        }
        return true;
    }

    private static IEnumerable<MapPoint> GetSiblings(MapPoint mapPoint)
        => mapPoint.parents.SelectMany(x => x.Children).Where(x => !ReferenceEquals(x, mapPoint));

    public static void EnqueueTypes(List<MapPointType> list, MapPointTypeCounts counts)
    {
        for (int i = 0; i < counts.NumOfRests; i++)
        {
            list.Add(MapPointType.RestSite);
        }
        for (int i = 0; i < counts.NumOfShops; i++)
        {
            list.Add(MapPointType.Shop);
        }
        for (int i = 0; i < counts.NumOfElites; i++)
        {
            list.Add(MapPointType.Elite);
        }
        for (int i = 0; i < counts.NumOfUnknowns; i++)
        {
            list.Add(MapPointType.Unknown);
        }
    }
}

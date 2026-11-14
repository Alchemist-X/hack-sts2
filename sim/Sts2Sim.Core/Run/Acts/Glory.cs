namespace Sts2Sim.Core.Run;

public sealed class Glory : ActModel
{
    public const string ActId = "GLORY";

    private static readonly string[] BossDiscoveryOrderIds =
    {
        "QUEEN_BOSS",
        "TEST_SUBJECT_BOSS",
        "AEONGLASS_BOSS"
    };

    private static readonly string[] AncientIds =
    {
        "NONUPEIPE",
        "TANX",
        "VAKUU"
    };

    private static readonly string[] EventIds =
    {
        "BATTLEWORN_DUMMY",
        "GRAVE_OF_THE_FORGOTTEN",
        "HUNGRY_FOR_MUSHROOMS",
        "REFLECTIONS",
        "ROUND_TEA_PARTY",
        "TRIAL",
        "TINKER_TIME"
    };

    // v0.113.0 Models.Acts/Glory.cs:30-41: + Shrine of the Warlord, + Thermae Nonupeipe, Tinker Time before Trial.
    private static readonly string[] EventIdsV0113 =
    {
        "BATTLEWORN_DUMMY",
        "GRAVE_OF_THE_FORGOTTEN",
        "HUNGRY_FOR_MUSHROOMS",
        "REFLECTIONS",
        "ROUND_TEA_PARTY",
        "SHRINE_OF_THE_WARLORD",
        "THERMAE_NONUPEIPE",
        "TINKER_TIME",
        "TRIAL"
    };

    // v0.113.0 event lists apply when the process runs the v0.113.0 rules (GameVersions.Default, the version the registries
    // are built for: the new events are [VersionExclusive("0.113.0")]); v0.111.0 keeps its list and draw order.
    private static readonly bool UseV0113EventIds = Version.Parse(GameVersions.Default) >= new Version(0, 113, 0);


    private static readonly string[] EncounterIds =
    {
        "AXEBOTS_NORMAL",
        "CONSTRUCT_MENAGERIE_NORMAL",
        "DEVOTED_SCULPTOR_WEAK",
        "AEONGLASS_BOSS",
        "FABRICATOR_NORMAL",
        "FROG_KNIGHT_NORMAL",
        "GLOBE_HEAD_NORMAL",
        "KNIGHTS_ELITE",
        "MECHA_KNIGHT_ELITE",
        "OWL_MAGISTRATE_NORMAL",
        "QUEEN_BOSS",
        "SCROLLS_OF_BITING_NORMAL",
        "SCROLLS_OF_BITING_WEAK",
        "SLIMED_BERSERKER_NORMAL",
        "SOUL_NEXUS_ELITE",
        "TEST_SUBJECT_BOSS",
        "THE_LOST_AND_FORGOTTEN_NORMAL",
        "TURRET_OPERATOR_WEAK"
    };

    public override string Id => ActId;

    public override int Index => 2;

    public override bool IsDefault => true;

    protected override int NumberOfWeakEncounters => 2;

    protected override int BaseNumberOfRooms => 13;

    public override IEnumerable<EncounterDef> BossDiscoveryOrder => BossDiscoveryOrderIds.Select(EncounterRegistry.Get).ToArray();

    public override IEnumerable<string> AllAncientIds => AncientIds;

    public override IEnumerable<string> AllEventIds => UseV0113EventIds ? EventIdsV0113 : EventIds;

    public override IEnumerable<string> EventIdsFor(bool v0113) => v0113 ? EventIdsV0113 : EventIds;

    public override IEnumerable<EncounterDef> GenerateAllEncounters() => EncounterIds.Where(EncounterRegistry.Defs.Contains).Select(EncounterRegistry.Get).ToArray();

    public override IReadOnlyList<string> DeclaredEncounterIds => EncounterIds;

    public override IEnumerable<string> GetUnlockedAncientIds(UnlockProfile state) => AllAncientIds.ToList();

    public override bool IsUnlocked(UnlockProfile unlockState) => true;

    public override MapPointTypeCounts GetMapPointTypes(Rng mapRng)
    {
        int restCount = mapRng.NextInt(5, 7);
        int unknownCount = MapPointTypeCounts.StandardRandomUnknownCount(mapRng) - 1;
        return new MapPointTypeCounts(unknownCount, restCount);
    }
}

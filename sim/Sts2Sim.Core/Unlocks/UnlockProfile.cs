using System.Collections.ObjectModel;
using Sts2Sim.Core.Registry;
using CardPoolTable = Sts2Sim.Core.Cards.CardPools;

namespace Sts2Sim.Core.Unlocks;

public sealed class UnlockProfile
{
    public const int AllNumberOfRuns = 999999999;

    public const string Silent1EpochId = "SILENT1_EPOCH";

    public const string Regent1EpochId = "REGENT1_EPOCH";

    public const string Necrobinder1EpochId = "NECROBINDER1_EPOCH";

    public const string Defect1EpochId = "DEFECT1_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool1Epoch.cs:10. Revealing it unlocks the Fool (Unlocks/UnlockState.cs:52-55).</summary>
    public const string Fool1EpochId = "FOOL1_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool2Epoch.cs:4. Unlocks ARROW_STAB, QUIVER, BLOSSOM_SHOT (FoolCardPool.cs:125-128).</summary>
    public const string Fool2EpochId = "FOOL2_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool3Epoch.cs:4. Unlocks EXERCISE_MAT, FERTILIZER, OCARINA (FoolRelicPool.cs GetUnlockedRelics).</summary>
    public const string Fool3EpochId = "FOOL3_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool4Epoch.cs:4. Unlocks the whole Fool potion pool: PRECISION_POTION, BOTTLED_SONG,
    /// CRYSTALLINE_EUPHORIA (FoolPotionPool.cs GetUnlockedPotions is empty until it is revealed).</summary>
    public const string Fool4EpochId = "FOOL4_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool5Epoch.cs:4. Unlocks WAH_TOUCH, KI_VERSE, CHO_LIMBS (FoolCardPool.cs:129-132).</summary>
    public const string Fool5EpochId = "FOOL5_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool6Epoch.cs:4. Unlocks WHITTLING_KNIFE, CONDUCTORS_BATON, TWINE (FoolRelicPool.cs).</summary>
    public const string Fool6EpochId = "FOOL6_EPOCH";

    /// <summary>v0.113.0 Timeline.Epochs/Fool7Epoch.cs:4. Unlocks SORROWFUL_STRIKE, ENNUI, GROWTH (FoolCardPool.cs:133-136).</summary>
    public const string Fool7EpochId = "FOOL7_EPOCH";

    /// <summary>The seven Fool epochs in order (FOOL1 unlocks the character, FOOL2..FOOL7 gate the Fool's own pools).</summary>
    public static readonly IReadOnlyList<string> FoolEpochIds = Array.AsReadOnly(new[]
    {
        Fool1EpochId, Fool2EpochId, Fool3EpochId, Fool4EpochId, Fool5EpochId, Fool6EpochId, Fool7EpochId
    });

    /// <summary>
    /// The Fool content switch, set by the final Fool integrator (fool/int, 2026-11-14) once every Fool model was merged.
    /// True: <see cref="DefaultFor"/> gives <see cref="AllIncludingFool"/> (the game's UnlockState.all on v0.113.0, 66 epochs,
    /// the profile the user's real game has) to every v0.113.0 run that names no profile. That changes Neow (Kaleidoscope
    /// needs six unlocked pools), Orobas, Prismatic Gem, Splash, The Lovers, Colorful Philosophers, Ocarina, Bottled Song and
    /// every recorded hash of a default-profile v0.113.0 run. v0.111.0 runs keep <see cref="All"/> (the game had no Fool),
    /// and <see cref="FoolLockedEnvVar"/> (or <see cref="UseFoolLocked"/>) selects the old Fool-locked default on v0.113.0
    /// for regression checks. The recordings parity tool runs the Fool itself on this switch (RecordingParity.CharacterPorted).
    /// </summary>
    public const bool FoolContentComplete = true;

    /// <summary>
    /// Environment variable that selects the Fool-LOCKED default profile (<see cref="All"/>) for v0.113.0 runs that name no
    /// profile: "1" / "true" / "yes" = locked, "0" / "false" / "no" / unset = the normal default (<see cref="AllIncludingFool"/>);
    /// any other value fails loudly. Read once per process (vec workers, the play server, sts2train eval all follow it), in the
    /// style of <see cref="GameVersions.ProcessVersionEnvVar"/>. Use it to check that the Fool content does not leak into a
    /// profile without the Fool: STS2_FOOL_LOCKED=1 reproduces every pre-Fool v0.113.0 reference run exactly.
    /// </summary>
    public const string FoolLockedEnvVar = "STS2_FOOL_LOCKED";

    /// <summary>The process-wide value of <see cref="FoolLockedEnvVar"/> (false when unset).</summary>
    public static readonly bool ProcessFoolLocked = ParseFoolLocked(Environment.GetEnvironmentVariable(FoolLockedEnvVar));

    private static readonly AsyncLocal<bool?> FoolLockedOverride = new();

    /// <summary>True when v0.113.0 runs that name no profile get the Fool-locked <see cref="All"/>: a <see cref="UseFoolLocked"/>
    /// scope on this async flow, else <see cref="ProcessFoolLocked"/>.</summary>
    public static bool DefaultFoolLocked => FoolLockedOverride.Value ?? ProcessFoolLocked;

    /// <summary>Parses a <see cref="FoolLockedEnvVar"/> value (null / blank = false).</summary>
    public static bool ParseFoolLocked(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return false;
        }
        switch (value.Trim().ToLowerInvariant())
        {
            case "1":
            case "true":
            case "yes":
                return true;
            case "0":
            case "false":
            case "no":
                return false;
            default:
                throw new ArgumentException($"{FoolLockedEnvVar}={value} is not a boolean (use 1 / 0)");
        }
    }

    /// <summary>Runs the rest of this async flow (until disposed) with <see cref="DefaultFoolLocked"/> = <paramref name="locked"/>.</summary>
    public static IDisposable UseFoolLocked(bool locked = true)
    {
        var previous = FoolLockedOverride.Value;
        FoolLockedOverride.Value = locked;
        return new RestoreFoolLocked(previous);
    }

    private sealed class RestoreFoolLocked : IDisposable
    {
        private readonly bool? _previous;

        public RestoreFoolLocked(bool? previous) => _previous = previous;

        public void Dispose() => FoolLockedOverride.Value = _previous;
    }

    private static readonly ReadOnlyCollection<string> EpochIds = Array.AsReadOnly(new[]
    {
        "ACT2_B_EPOCH", "ACT3_B_EPOCH", "COLORLESS1_EPOCH", "COLORLESS2_EPOCH", "COLORLESS3_EPOCH", "COLORLESS4_EPOCH",
        "COLORLESS5_EPOCH", "CUSTOM_AND_SEEDS_EPOCH", "DAILY_RUN_EPOCH", "DARV_EPOCH", "DEFECT1_EPOCH", "DEFECT2_EPOCH",
        "DEFECT3_EPOCH", "DEFECT4_EPOCH", "DEFECT5_EPOCH", "DEFECT6_EPOCH", "DEFECT7_EPOCH", "EVENT1_EPOCH",
        "EVENT2_EPOCH", "EVENT3_EPOCH", "IRONCLAD2_EPOCH", "IRONCLAD3_EPOCH", "IRONCLAD4_EPOCH", "IRONCLAD5_EPOCH",
        "IRONCLAD6_EPOCH", "IRONCLAD7_EPOCH", "NECROBINDER1_EPOCH", "NECROBINDER2_EPOCH", "NECROBINDER3_EPOCH",
        "NECROBINDER4_EPOCH", "NECROBINDER5_EPOCH", "NECROBINDER6_EPOCH", "NECROBINDER7_EPOCH", "NEOW_EPOCH",
        "OROBAS_EPOCH", "POTION1_EPOCH", "POTION2_EPOCH", "REGENT1_EPOCH", "REGENT2_EPOCH", "REGENT3_EPOCH",
        "REGENT4_EPOCH", "REGENT5_EPOCH", "REGENT6_EPOCH", "REGENT7_EPOCH", "RELIC1_EPOCH", "RELIC2_EPOCH",
        "RELIC3_EPOCH", "RELIC4_EPOCH", "RELIC5_EPOCH", "SILENT1_EPOCH", "SILENT2_EPOCH", "SILENT3_EPOCH",
        "SILENT4_EPOCH", "SILENT5_EPOCH", "SILENT6_EPOCH", "SILENT7_EPOCH", "UNDERDOCKS_EPOCH",
    });

    private static readonly ReadOnlyCollection<string> EncounterIds = Array.AsReadOnly(new[]
    {
        "BYGONE_EFFIGY_ELITE", "BYRDONIS_ELITE", "CEREMONIAL_BEAST_BOSS", "CUBEX_CONSTRUCT_NORMAL", "FLYCONID_NORMAL",
        "FOGMOG_NORMAL", "FUZZY_WURM_CRAWLER_WEAK", "INKLETS_NORMAL", "MAWLER_NORMAL", "NIBBITS_NORMAL", "NIBBITS_WEAK",
        "OVERGROWTH_CRAWLERS", "PHROG_PARASITE_ELITE", "RUBY_RAIDERS_NORMAL", "SHRINKER_BEETLE_WEAK", "SLIMES_NORMAL",
        "SLIMES_WEAK", "SLITHERING_STRANGLER_NORMAL", "SNAPPING_JAXFRUIT_NORMAL", "THE_KIN_BOSS", "VANTOM_BOSS",
        "VINE_SHAMBLER_NORMAL",
        "CORPSE_SLUGS_NORMAL", "CORPSE_SLUGS_WEAK", "CULTISTS_NORMAL", "FOSSIL_STALKER_NORMAL", "GREMLIN_MERC_NORMAL",
        "HAUNTED_SHIP_NORMAL", "LAGAVULIN_MATRIARCH_BOSS", "LIVING_FOG_NORMAL", "PHANTASMAL_GARDENERS_ELITE",
        "PUNCH_CONSTRUCT_NORMAL", "SEAPUNK_NORMAL", "SEAPUNK_WEAK", "SEWER_CLAM_NORMAL", "SKULKING_COLONY_ELITE",
        "SLUDGE_SPINNER_WEAK", "SOUL_FYSH_BOSS", "TERROR_EEL_ELITE", "TOADPOLES_WEAK", "TWO_TAILED_RATS_NORMAL",
        "WATERFALL_GIANT_BOSS",
        "BOWLBUGS_NORMAL", "BOWLBUGS_WEAK", "CHOMPERS_NORMAL", "DECIMILLIPEDE_ELITE", "ENTOMANCER_ELITE",
        "EXOSKELETONS_NORMAL", "EXOSKELETONS_WEAK", "HUNTER_KILLER_NORMAL", "KAISER_CRAB_BOSS", "INFESTED_PRISMS_ELITE",
        "KNOWLEDGE_DEMON_BOSS", "LOUSE_PROGENITOR_NORMAL", "MYTES_NORMAL", "OVICOPTER_NORMAL", "SLUMBERING_BEETLE_NORMAL",
        "SPINY_TOAD_NORMAL", "THE_INSATIABLE_BOSS", "THE_OBSCURA_NORMAL", "THIEVING_HOPPER_WEAK", "TUNNELER_WEAK",
        "AXEBOTS_NORMAL", "CONSTRUCT_MENAGERIE_NORMAL", "DEVOTED_SCULPTOR_WEAK", "AEONGLASS_BOSS", "FABRICATOR_NORMAL",
        "FROG_KNIGHT_NORMAL", "GLOBE_HEAD_NORMAL", "KNIGHTS_ELITE", "MECHA_KNIGHT_ELITE", "OWL_MAGISTRATE_NORMAL",
        "QUEEN_BOSS", "SCROLLS_OF_BITING_NORMAL", "SCROLLS_OF_BITING_WEAK", "SLIMED_BERSERKER_NORMAL", "SOUL_NEXUS_ELITE",
        "TEST_SUBJECT_BOSS", "THE_LOST_AND_FORGOTTEN_NORMAL", "TURRET_OPERATOR_WEAK",
        "FAKE_MERCHANT_EVENT_ENCOUNTER", "MYSTERIOUS_KNIGHT_EVENT_ENCOUNTER", "BATTLEWORN_DUMMY_EVENT_V1_ENCOUNTER",
        "BATTLEWORN_DUMMY_EVENT_V2_ENCOUNTER", "BATTLEWORN_DUMMY_EVENT_V3_ENCOUNTER",
    });

    // v0.113.0 adds nine epochs (Timeline.Epochs/BlitzEpoch.cs, DreadEpoch.cs, Fool1Epoch.cs .. Fool7Epoch.cs). They are valid
    // ids (a v0.113.0 save may carry them) but are NOT part of All / AllEpochIds: All is "everything unlocked except the
    // Fool", the default profile of v0.111.0 runs and of Fool-locked v0.113.0 runs (DefaultFor). The other eight are rule-neutral for a non-Fool run:
    // BLITZ / DREAD only enable menu modes (Nodes.Screens.MainMenu/NSingleplayerSubmenu.cs:158-163), FOOL2..FOOL7 only
    // gate Fool pool content (Models.CardPools/FoolCardPool.cs, Models.RelicPools/FoolRelicPool.cs,
    // Models.PotionPools/FoolPotionPool.cs), which a run sees only when FOOL1_EPOCH unlocks the Fool.
    private static readonly ReadOnlyCollection<string> EpochIdsV0113Only = Array.AsReadOnly(new[]
    {
        "BLITZ_EPOCH", "DREAD_EPOCH", Fool1EpochId, "FOOL2_EPOCH", "FOOL3_EPOCH", "FOOL4_EPOCH", "FOOL5_EPOCH",
        "FOOL6_EPOCH", "FOOL7_EPOCH",
    });

    private static readonly IdNode? ValidEpochs = IdNode.Build(EpochIds.Concat(EpochIdsV0113Only), out _);

    public static readonly UnlockProfile None = new(Array.Empty<string>(), Array.Empty<string>(), 0);

    /// <summary>Every v0.111.0 epoch revealed. On v0.113.0 this is "everything unlocked except the Fool" (FOOL1_EPOCH not
    /// revealed); it is the default of v0.111.0 runs and of Fool-locked v0.113.0 runs (<see cref="DefaultFor"/>), and the real
    /// game must use the same profile to match a run made with it.</summary>
    public static readonly UnlockProfile All = new(EpochIds, EncounterIds, AllNumberOfRuns);

    /// <summary>The game's UnlockState.all on v0.113.0 (Unlocks/UnlockState.cs:17: every epoch, the Fool included).</summary>
    public static readonly UnlockProfile AllIncludingFool = new(EpochIds.Concat(EpochIdsV0113Only), EncounterIds, AllNumberOfRuns);

    /// <summary>The profile of a run that names none on the current rules (<see cref="GameVersions.Current"/>); see
    /// <see cref="DefaultFor"/>.</summary>
    public static UnlockProfile Default => DefaultFor(GameVersions.Current);

    /// <summary>
    /// The profile of a run on <paramref name="gameVersion"/> rules that names none (<see cref="RunConfig.Unlocks"/>,
    /// <see cref="RunState"/> factories): v0.111.0 = <see cref="All"/> (unchanged since before the Fool); v0.113.0 =
    /// <see cref="AllIncludingFool"/> (the game's UnlockState.all, the user's profile), or <see cref="All"/> when
    /// <see cref="DefaultFoolLocked"/> (<see cref="FoolLockedEnvVar"/>).
    /// </summary>
    public static UnlockProfile DefaultFor(string gameVersion)
    {
        if (!FoolContentComplete || !GameVersions.IsV0113(gameVersion) || DefaultFoolLocked)
        {
            return All;
        }
        return AllIncludingFool;
    }

    private readonly IdNode? _unlockedEpochIds;
    private readonly int _unlockedEpochCount;
    private readonly IdNode? _encountersSeen;
    private readonly int _encountersSeenCount;

    public UnlockProfile(IEnumerable<string> unlockedEpochIds, IEnumerable<string> encountersSeen, int numberOfRuns)
    {
        ArgumentNullException.ThrowIfNull(unlockedEpochIds);
        ArgumentNullException.ThrowIfNull(encountersSeen);
        _unlockedEpochIds = IdNode.Build(unlockedEpochIds.Where(IsValidEpoch), out _unlockedEpochCount);
        _encountersSeen = IdNode.Build(encountersSeen, out _encountersSeenCount);
        NumberOfRuns = numberOfRuns;
        Digest = ComputeDigest();
    }

    public UnlockProfile(IEnumerable<UnlockProfile> profiles)
    {
        ArgumentNullException.ThrowIfNull(profiles);
        var array = profiles.ToArray();
        var epochs = new List<string>();
        var encounters = new List<string>();
        int runs = int.MinValue;
        for (int i = 0; i < array.Length; i++)
        {
            array[i]._unlockedEpochIds?.AppendInOrder(epochs);
            array[i]._encountersSeen?.AppendInOrder(encounters);
            runs = Math.Max(runs, array[i].NumberOfRuns);
        }
        if (array.Length == 0)
        {
            throw new InvalidOperationException("Sequence contains no elements");
        }
        _unlockedEpochIds = IdNode.Build(epochs.Where(IsValidEpoch), out _unlockedEpochCount);
        _encountersSeen = IdNode.Build(encounters, out _encountersSeenCount);
        NumberOfRuns = runs;
        Digest = ComputeDigest();
    }

    public static IReadOnlyList<string> AllEpochIds => EpochIds;

    public static IReadOnlyList<string> AllEncounterIds => EncounterIds;

    /// <summary>The epoch ids that exist only on v0.113.0 (BLITZ, DREAD, FOOL1..FOOL7); valid, but not in <see cref="All"/>.</summary>
    public static IReadOnlyList<string> V0113OnlyEpochIds => EpochIdsV0113Only;

    /// <summary>Explicit "Fool unlocked" flag: FOOL1_EPOCH revealed (default false, also false in <see cref="All"/>).
    /// Only meaningful on v0.113.0 rules; v0.111.0 has no Fool and ignores it.</summary>
    public bool FoolUnlocked => IsEpochRevealed(Fool1EpochId);

    /// <summary>This profile with FOOL1_EPOCH revealed (<paramref name="unlocked"/> true) or hidden (false).</summary>
    public UnlockProfile WithFoolUnlocked(bool unlocked)
    {
        if (unlocked == FoolUnlocked)
        {
            return this;
        }
        var epochs = UnlockedEpochIds().Where(e => !string.Equals(e, Fool1EpochId, StringComparison.Ordinal)).ToList();
        if (unlocked)
        {
            epochs.Add(Fool1EpochId);
        }
        return new UnlockProfile(epochs, EncountersSeen(), NumberOfRuns);
    }

    /// <summary>
    /// The profile a run as <paramref name="characterId"/> on <paramref name="gameVersion"/> rules plays under. The game offers
    /// only the characters of UnlockState.Characters (Unlocks/UnlockState.cs:31-58), and the Fool is among them only when
    /// FOOL1_EPOCH is revealed (:52-55); a Fool run therefore always has FOOL1_EPOCH revealed, and this returns the profile
    /// with it revealed (FOOL2..FOOL7 stay as given: they gate the Fool's own card, relic and potion pools). Every other
    /// character gets the profile unchanged. The Fool exists only under v0.113.0 rules: a Fool run on older rules throws.
    /// </summary>
    public UnlockProfile ForRunAs(string characterId, string gameVersion)
    {
        ArgumentNullException.ThrowIfNull(characterId);
        if (!string.Equals(characterId, CardPoolTable.FoolCharacterId, StringComparison.Ordinal))
        {
            return this;
        }
        if (!GameVersions.IsV0113(gameVersion))
        {
            throw new NotSupportedException($"The Fool exists only under v0.113.0 rules (ModelDb.AllCharacters); a run on {gameVersion} cannot be the Fool.");
        }
        return WithFoolUnlocked(true);
    }

    public int NumberOfRuns { get; }

    public ulong Digest { get; }

    public static bool IsValidEpoch(string epochId) => IdNode.Contains(ValidEpochs, epochId);

    public bool IsEpochRevealed(string epochId) => IdNode.Contains(_unlockedEpochIds, epochId);

    public int EpochUnlockCount() => _unlockedEpochCount;

    public bool HasSeenEncounter(string encounterId) => IdNode.Contains(_encountersSeen, encounterId);

    public int EncountersSeenCount => _encountersSeenCount;

    /// <summary>v0.111.0 UnlockState.Characters (no Fool). On v0.113.0 use <see cref="CharactersFor"/>; the two agree
    /// whenever the Fool is locked.</summary>
    public IReadOnlyList<string> Characters => CharactersFor(false);

    /// <summary>UnlockState.Characters of the given rules version: ModelDb.AllCharacters in order, minus the characters whose
    /// epoch is not revealed. v0.113.0 Unlocks/UnlockState.cs:31-58 (Fool removed unless FOOL1_EPOCH is revealed, :52-55).</summary>
    public IReadOnlyList<string> CharactersFor(bool isV0113)
    {
        var characters = new List<string>(CardPoolTable.AllCharacterIdsFor(isV0113));
        if (!IsEpochRevealed(Silent1EpochId))
        {
            characters.Remove(CardPoolTable.SilentCharacterId);
        }
        if (!IsEpochRevealed(Regent1EpochId))
        {
            characters.Remove(CardPoolTable.RegentCharacterId);
        }
        if (!IsEpochRevealed(Necrobinder1EpochId))
        {
            characters.Remove(CardPoolTable.NecrobinderCharacterId);
        }
        if (!IsEpochRevealed(Defect1EpochId))
        {
            characters.Remove(CardPoolTable.DefectCharacterId);
        }
        if (!IsEpochRevealed(Fool1EpochId))
        {
            characters.Remove(CardPoolTable.FoolCharacterId);
        }
        return characters;
    }

    /// <summary>v0.111.0 UnlockState.CharacterCardPools (no Fool); see <see cref="CharacterCardPoolsFor"/>.</summary>
    public IReadOnlyList<CardPool> CharacterCardPools => CharacterCardPoolsFor(false);

    /// <summary>UnlockState.CharacterCardPools (Unlocks/UnlockState.cs:77): the unlocked characters' pools, in order (the Fool
    /// pool last when FOOL1_EPOCH is revealed on v0.113.0).</summary>
    public IReadOnlyList<CardPool> CharacterCardPoolsFor(bool isV0113)
    {
        var characters = CharactersFor(isV0113);
        var pools = new List<CardPool>(characters.Count);
        for (int i = 0; i < characters.Count; i++)
        {
            pools.Add(CardPoolTable.ForCharacter(characters[i]));
        }
        return pools;
    }

    /// <summary>v0.111.0 UnlockState.CardPools; see <see cref="CardPoolsFor"/>.</summary>
    public IReadOnlyList<CardPool> CardPools => CardPoolsFor(false);

    /// <summary>UnlockState.CardPools (Unlocks/UnlockState.cs): character pools then the shared pools, distinct.</summary>
    public IReadOnlyList<CardPool> CardPoolsFor(bool isV0113)
    {
        var pools = new List<CardPool>(CharacterCardPoolsFor(isV0113));
        var shared = CardPoolTable.AllSharedCardPools;
        for (int i = 0; i < shared.Count; i++)
        {
            if (!pools.Contains(shared[i]))
            {
                pools.Add(shared[i]);
            }
        }
        return pools;
    }

    public IReadOnlyList<string> UnlockedEpochIds()
    {
        var list = new List<string>(_unlockedEpochCount);
        _unlockedEpochIds?.AppendInOrder(list);
        return list;
    }

    public IReadOnlyList<string> EncountersSeen()
    {
        var list = new List<string>(_encountersSeenCount);
        _encountersSeen?.AppendInOrder(list);
        return list;
    }

    public void WriteCanonical(CanonicalWriter w)
    {
        w.WriteTag(UnlockCanonicalTags.Profile);
        w.WriteUInt64(Digest);
    }

    private ulong ComputeDigest()
    {
        var w = new CanonicalWriter(1024);
        w.WriteTag(UnlockCanonicalTags.DigestEpochs);
        w.WriteCount(_unlockedEpochCount);
        WriteIds(w, _unlockedEpochIds);
        w.WriteTag(UnlockCanonicalTags.DigestEncounters);
        w.WriteCount(_encountersSeenCount);
        WriteIds(w, _encountersSeen);
        w.WriteInt32(NumberOfRuns);
        return StateHasher.Hash(w.WrittenSpan);
    }

    private static void WriteIds(CanonicalWriter w, IdNode? root)
    {
        var ids = new List<string>();
        root?.AppendInOrder(ids);
        for (int i = 0; i < ids.Count; i++)
        {
            w.WriteString(ids[i]);
        }
    }

    private sealed class IdNode
    {
        private readonly string _id;
        private readonly IdNode? _left;
        private readonly IdNode? _right;

        private IdNode(string id, IdNode? left, IdNode? right)
        {
            _id = id;
            _left = left;
            _right = right;
        }

        public static IdNode? Build(IEnumerable<string> ids, out int count)
        {
            var sorted = new SortedSet<string>(ids, StringComparer.Ordinal);
            var array = new string[sorted.Count];
            sorted.CopyTo(array);
            count = array.Length;
            return Build(array, 0, array.Length);
        }

        private static IdNode? Build(string[] sorted, int start, int end)
        {
            if (start >= end)
            {
                return null;
            }
            int mid = start + ((end - start) >> 1);
            return new IdNode(sorted[mid], Build(sorted, start, mid), Build(sorted, mid + 1, end));
        }

        public static bool Contains(IdNode? node, string id)
        {
            if (id is null)
            {
                return false;
            }
            while (node != null)
            {
                int c = string.CompareOrdinal(id, node._id);
                if (c == 0)
                {
                    return true;
                }
                node = c < 0 ? node._left : node._right;
            }
            return false;
        }

        public void AppendInOrder(List<string> buffer)
        {
            _left?.AppendInOrder(buffer);
            buffer.Add(_id);
            _right?.AppendInOrder(buffer);
        }
    }
}

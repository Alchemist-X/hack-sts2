using System.Collections.Frozen;
using System.Reflection;

namespace Sts2Sim.Core.Registry;

[AttributeUsage(AttributeTargets.Class, Inherited = false)]
public sealed class SimExcludeAttribute : Attribute
{
}

[AttributeUsage(AttributeTargets.Class, Inherited = false)]
public sealed class VersionExclusiveAttribute : Attribute
{
    public VersionExclusiveAttribute(string gameVersion)
    {
        ArgumentException.ThrowIfNullOrEmpty(gameVersion);
        GameVersion = gameVersion;
    }

    public string GameVersion { get; }
}

/// <summary>
/// A FROZEN COPY of a model as an older game version defined it (docs/version-migration-playbook.md, "Gating old
/// rules"): the class carries the same model id as the current class, is never part of the registries'
/// <see cref="GameVersions.Default"/> tables (ids, vocabularies and pins are unchanged), and replaces the current class
/// in <see cref="DefTable{T}.Get"/> / <see cref="ModelTable{T}.Create"/> / <see cref="PowerRegistry.Create"/> while
/// <see cref="GameVersions.Current"/> lies in [<see cref="From"/>, <see cref="Until"/>] (inclusive; From null = any
/// older version). Restore the old file from git nearly verbatim, rename the class to <c>&lt;Name&gt;V&lt;version&gt;</c>
/// and put it under the model's <c>Defs/V&lt;version&gt;/</c> folder.
/// </summary>
[AttributeUsage(AttributeTargets.Class, Inherited = false)]
public sealed class RulesUntilAttribute : Attribute
{
    public RulesUntilAttribute(string until)
    {
        ArgumentException.ThrowIfNullOrEmpty(until);
        Until = until;
    }

    /// <summary>The last game version whose rules this copy implements.</summary>
    public string Until { get; }

    /// <summary>The first game version whose rules this copy implements (null: every version up to <see cref="Until"/>).</summary>
    public string? From { get; init; }

    public bool Covers(string gameVersion) =>
        GameVersions.IsAtLeast(Until, gameVersion) && (From == null || GameVersions.IsAtLeast(gameVersion, From));
}

public static class GameVersions
{
    public const string Default = "0.113.0";

    public const string V0111 = "0.111.0";

    public const string V0113 = "0.113.0";

    /// <summary>Game versions whose rules the sim implements (rule switches are keyed on these).</summary>
    public static readonly IReadOnlyList<string> Known = new[] { V0111, V0113 };

    /// <summary>
    /// True when <see cref="Default"/> carries the v0.113.0 rules (ad-hoc RNGs and default arguments follow it). A constant so
    /// it can be a default argument; flip it together with <see cref="Default"/> (V0113KernelTests checks they agree).
    /// </summary>
    public const bool DefaultIsV0113 = true;

    public static bool IsKnown(string gameVersion) => Known.Contains(gameVersion, StringComparer.Ordinal);

    private static readonly AsyncLocal<string?> CurrentOverride = new();

    /// <summary>
    /// The rules version new runs, combats and ad-hoc RNGs default to (<see cref="RunConfig.GameVersion"/>,
    /// <see cref="Random.Rng.ReseededShuffle"/>, map and event lists): <see cref="Default"/>, unless a <see cref="Use"/>
    /// scope on this async flow says otherwise (v0.111.0 goldens and old-corpus replays). The registries stay
    /// <see cref="Default"/>'s (process-wide): only rules keyed on the version follow the scope.
    /// </summary>
    public static string Current => CurrentOverride.Value ?? ProcessDefault;

    /// <summary>Environment variable that sets the process-wide rules version (e.g. "0.111.0" for an old-rules evaluation).</summary>
    public const string ProcessVersionEnvVar = "STS2_GAME_VERSION";

    /// <summary>
    /// Second accepted name of <see cref="ProcessVersionEnvVar"/> (used by the model/v0113-effects scripts). Both names go
    /// through the one implementation below; when both are set they must name the same version.
    /// </summary>
    public const string ProcessVersionEnvVarAlias = "STS2SIM_GAME_VERSION";

    /// <summary>
    /// The version <see cref="Current"/> falls back to outside a <see cref="Use"/> scope: <see cref="ProcessVersionEnvVar"/>
    /// (or <see cref="ProcessVersionEnvVarAlias"/>) when set (it must be one of <see cref="Known"/>, with or without a leading
    /// "v"; an unknown value fails loudly), else <see cref="Default"/>. Read once per process, so every thread (vec workers,
    /// the play server) follows it. Old-rules content is selected through the frozen copies (<see cref="RulesUntilAttribute"/>)
    /// and the inline version branches, both keyed on <see cref="Current"/>.
    /// </summary>
    public static readonly string ProcessDefault = ReportProcessDefault(ResolveProcessDefault(
        Environment.GetEnvironmentVariable(ProcessVersionEnvVar),
        Environment.GetEnvironmentVariable(ProcessVersionEnvVarAlias)));

    /// <summary>
    /// Prints <c>sts2sim: rules version X ...</c> on stderr when the process runs non-default rules, so a log proves the
    /// switch took effect (scripts/analysis/effects_e2e.sh refuses an old-rules result without this line). Stderr only.
    /// </summary>
    private static string ReportProcessDefault(string v)
    {
        if (!string.Equals(v, Default, StringComparison.Ordinal))
        {
            Console.Error.WriteLine(
                $"sts2sim: rules version {v} ({ProcessVersionEnvVar} / {ProcessVersionEnvVarAlias}; registries {Default})");
        }
        return v;
    }

    public static string ResolveProcessDefault(string? envValue) => ResolveProcessDefault(envValue, null);

    /// <summary>Resolves the two environment names; both set to different versions fails loudly.</summary>
    public static string ResolveProcessDefault(string? envValue, string? aliasValue)
    {
        var a = ParseProcessVersion(ProcessVersionEnvVar, envValue);
        var b = ParseProcessVersion(ProcessVersionEnvVarAlias, aliasValue);
        if (a != null && b != null && !string.Equals(a, b, StringComparison.Ordinal))
        {
            throw new ArgumentException(
                $"{ProcessVersionEnvVar}={envValue} and {ProcessVersionEnvVarAlias}={aliasValue} name different game versions");
        }
        var v = a ?? b;
        return v ?? Default;
    }

    private static string? ParseProcessVersion(string name, string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return null;
        }
        var v = value.Trim();
        if (v.StartsWith('v') || v.StartsWith('V'))
        {
            v = v[1..];
        }
        if (!IsKnown(v))
        {
            throw new ArgumentException($"{name}={value} is not a known game version (known: {string.Join(", ", Known)})");
        }
        return v;
    }

    public static bool CurrentIsV0113 => IsV0113(Current);

    /// <summary>Runs the rest of this async flow (until disposed) with <see cref="Current"/> = <paramref name="gameVersion"/>.</summary>
    public static IDisposable Use(string gameVersion)
    {
        if (!IsKnown(gameVersion))
        {
            throw new ArgumentException($"unknown game version {gameVersion}", nameof(gameVersion));
        }
        var previous = CurrentOverride.Value;
        CurrentOverride.Value = gameVersion;
        return new Restore(previous);
    }

    private sealed class Restore : IDisposable
    {
        private readonly string? _previous;

        public Restore(string? previous) => _previous = previous;

        public void Dispose() => CurrentOverride.Value = _previous;
    }

    /// <summary>Numeric dotted-version comparison ("0.113.0" &gt;= "0.111.0").</summary>
    public static bool IsAtLeast(string gameVersion, string minimum)
    {
        ArgumentException.ThrowIfNullOrEmpty(gameVersion);
        ArgumentException.ThrowIfNullOrEmpty(minimum);
        return System.Version.Parse(gameVersion).CompareTo(System.Version.Parse(minimum)) >= 0;
    }

    /// <summary>True for v0.113.0 rules (seeding, map generation, relic pool, shop and rest-site changes).</summary>
    public static bool IsV0113(string gameVersion)
    {
        // hot path (every RNG, CombatState.IsV0113 / RunState.IsV0113 check): the known versions without parsing
        if (string.Equals(gameVersion, V0113, StringComparison.Ordinal))
        {
            return true;
        }
        if (string.Equals(gameVersion, V0111, StringComparison.Ordinal))
        {
            return false;
        }
        return IsAtLeast(gameVersion, V0113);
    }

    public static bool IsIncluded(Type type, string gameVersion)
    {
        if (type.GetCustomAttribute<RulesUntilAttribute>(false) is { } until && !until.Covers(gameVersion))
        {
            return false;
        }
        var exclusive = type.GetCustomAttribute<VersionExclusiveAttribute>(false);
        return exclusive is null || string.Equals(exclusive.GameVersion, gameVersion, StringComparison.Ordinal);
    }

    /// <summary>True when <see cref="Current"/> is the registries' version (<see cref="Default"/>): frozen copies are
    /// never consulted then, so the current rules' lookups are exactly what they were before copies existed.</summary>
    public static bool CurrentIsDefault => string.Equals(Current, Default, StringComparison.Ordinal);
}

/// <summary>
/// The frozen copies (<see cref="RulesUntilAttribute"/>) of one model base type, per older game version: id -> type.
/// Built next to the <see cref="GameVersions.Default"/> table; every copy's id must name a model of that table (one
/// model id per model).
/// </summary>
public sealed class FrozenCopies
{
    private readonly FrozenDictionary<string, FrozenDictionary<string, Type>> _byVersion;

    private FrozenCopies(FrozenDictionary<string, FrozenDictionary<string, Type>> byVersion) => _byVersion = byVersion;

    /// <summary>Null when the base type has no frozen copy at all (the lookups then never read <see cref="GameVersions.Current"/>).</summary>
    public static FrozenCopies? Build<T>(Func<Type, string> idOfType, string registryVersion, Func<string, bool> currentHasId)
    {
        var baseType = typeof(T);
        var copies = baseType.Assembly.GetTypes()
            .Where(t => t.IsClass && !t.IsAbstract && baseType.IsAssignableFrom(t) && t.GetConstructor(Type.EmptyTypes) != null
                        && !t.IsDefined(typeof(SimExcludeAttribute), false) && t.IsDefined(typeof(RulesUntilAttribute), false))
            .OrderBy(t => t.FullName, StringComparer.Ordinal)
            .ToList();
        if (copies.Count == 0)
        {
            return null;
        }
        var byVersion = new Dictionary<string, FrozenDictionary<string, Type>>(StringComparer.Ordinal);
        foreach (var v in GameVersions.Known)
        {
            if (string.Equals(v, registryVersion, StringComparison.Ordinal))
            {
                continue;
            }
            var map = new Dictionary<string, Type>(StringComparer.Ordinal);
            foreach (var t in copies)
            {
                if (!t.GetCustomAttribute<RulesUntilAttribute>(false)!.Covers(v))
                {
                    continue;
                }
                var id = idOfType(t);
                if (!currentHasId(id))
                {
                    throw new InvalidOperationException($"frozen copy {t.FullName} has id '{id}', which no current {baseType.Name} has (a copy replaces a model; it never adds one)");
                }
                if (!map.TryAdd(id, t))
                {
                    throw new InvalidOperationException($"two frozen copies of {baseType.Name} '{id}' cover {v}: {map[id].FullName} and {t.FullName}");
                }
            }
            if (map.Count > 0)
            {
                byVersion[v] = map.ToFrozenDictionary(StringComparer.Ordinal);
            }
        }
        return new FrozenCopies(byVersion.ToFrozenDictionary(StringComparer.Ordinal));
    }

    /// <summary>The copy of <paramref name="id"/> in force for <see cref="GameVersions.Current"/>, or null (use the current model).</summary>
    public Type? ForCurrent(string id)
    {
        if (GameVersions.CurrentIsDefault)
        {
            return null;
        }
        return _byVersion.TryGetValue(GameVersions.Current, out var map) && map.TryGetValue(id, out var t) ? t : null;
    }

    /// <summary>All copies (version -> id -> type), for tests and tools.</summary>
    public IReadOnlyDictionary<string, FrozenDictionary<string, Type>> ByVersion => _byVersion;
}

public sealed class DefTable<T> where T : class
{
    private readonly FrozenDictionary<string, T> _byId;
    private readonly string[] _ids;
    // frozen copies (RulesUntilAttribute): one prototype per (older version, id); null when T has none
    private readonly FrozenDictionary<string, FrozenDictionary<string, T>>? _copies;

    internal DefTable(FrozenDictionary<string, T> byId, FrozenDictionary<string, FrozenDictionary<string, T>>? copies = null)
    {
        _byId = byId;
        _ids = byId.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray();
        _copies = copies;
    }

    public int Count => _ids.Length;

    public IReadOnlyList<string> AllIds => _ids;

    public T Get(string id)
    {
        if (_copies != null && CopyFor(id) is { } copy)
        {
            return copy;
        }
        return _byId.TryGetValue(id, out var def)
            ? def
            : throw new KeyNotFoundException($"No {typeof(T).Name} registered with id '{id}'");
    }

    public bool TryGet(string id, out T def)
    {
        if (_copies != null && CopyFor(id) is { } copy)
        {
            def = copy;
            return true;
        }
        if (_byId.TryGetValue(id, out var found))
        {
            def = found;
            return true;
        }
        def = null!;
        return false;
    }

    /// <summary>The frozen copy of <paramref name="id"/> for <see cref="GameVersions.Current"/>, or null.</summary>
    private T? CopyFor(string id)
    {
        if (GameVersions.CurrentIsDefault)
        {
            return null;
        }
        return _copies!.TryGetValue(GameVersions.Current, out var map) && map.TryGetValue(id, out var t) ? t : null;
    }

    /// <summary>The current model of <paramref name="id"/> whatever <see cref="GameVersions.Current"/> says (tests, tools).</summary>
    public T GetCurrent(string id) => _byId[id];

    /// <summary>
    /// <see cref="TryGet"/> without frozen copies: what a process-wide cache of models must store (and pass through
    /// <see cref="Resolve"/> on the way out), so that the cache is the same whichever rules version fills it first.
    /// </summary>
    public bool TryGetCurrent(string id, out T def)
    {
        if (_byId.TryGetValue(id, out var found))
        {
            def = found;
            return true;
        }
        def = null!;
        return false;
    }

    /// <summary>True when some model has a frozen copy for <see cref="GameVersions.Current"/> (callers that cached
    /// current models then pass them through <see cref="Resolve"/>).</summary>
    public bool HasCopiesForCurrent => _copies != null && !GameVersions.CurrentIsDefault && _copies.ContainsKey(GameVersions.Current);

    /// <summary>
    /// <paramref name="def"/>, or its frozen copy for <see cref="GameVersions.Current"/> when <paramref name="def"/> is
    /// this table's current model of an id that has one. For caches that hold current models (card pools, the card
    /// catalog) and for the CardInstance constructor, so a model reached through a cache follows the rules version too.
    /// </summary>
    public T Resolve(T def, Func<T, string> idOf)
    {
        if (_copies == null || GameVersions.CurrentIsDefault)
        {
            return def;
        }
        var id = idOf(def);
        return _byId.TryGetValue(id, out var current) && ReferenceEquals(current, def) && CopyFor(id) is { } copy ? copy : def;
    }

    /// <summary>The current model of <paramref name="id"/> and every frozen copy of it (caches keyed by model type
    /// must cover all of them, whichever version first fills them).</summary>
    public IEnumerable<T> AllDefsOf(string id)
    {
        if (_byId.TryGetValue(id, out var def))
        {
            yield return def;
        }
        if (_copies == null)
        {
            yield break;
        }
        foreach (var map in _copies.Values)
        {
            if (map.TryGetValue(id, out var copy))
            {
                yield return copy;
            }
        }
    }

    public bool Contains(string id) => _byId.ContainsKey(id);
}

public static class DefDiscovery
{
    public static IEnumerable<Type> ConcreteSubclassesOf<T>() => ConcreteSubclassesOf<T>(GameVersions.Default);

    public static IEnumerable<Type> ConcreteSubclassesOf<T>(string gameVersion)
    {
        var baseType = typeof(T);
        return baseType.Assembly.GetTypes()
            .Where(t => t.IsClass && !t.IsAbstract && baseType.IsAssignableFrom(t)
                        && t.GetConstructor(Type.EmptyTypes) != null
                        && !t.IsDefined(typeof(SimExcludeAttribute), false)
                        && GameVersions.IsIncluded(t, gameVersion))
            .OrderBy(t => t.FullName, StringComparer.Ordinal);
    }

    public static DefTable<T> Build<T>(Func<T, string> idOf) where T : class => Build(idOf, GameVersions.Default);

    public static DefTable<T> Build<T>(Func<T, string> idOf, string gameVersion) where T : class
    {
        var map = new Dictionary<string, T>(StringComparer.Ordinal);
        foreach (var type in ConcreteSubclassesOf<T>(gameVersion))
        {
            var instance = (T)Activator.CreateInstance(type)!;
            var id = idOf(instance);
            if (string.IsNullOrEmpty(id))
            {
                throw new InvalidOperationException($"{type.FullName} has an empty id");
            }
            if (!map.TryAdd(id, instance))
            {
                throw new InvalidOperationException($"Duplicate {typeof(T).Name} id '{id}': {map[id].GetType().FullName} and {type.FullName}");
            }
        }
        var copies = FrozenCopies.Build<T>(t => idOf((T)Activator.CreateInstance(t)!), gameVersion, map.ContainsKey);
        FrozenDictionary<string, FrozenDictionary<string, T>>? protos = null;
        if (copies != null)
        {
            protos = copies.ByVersion.ToFrozenDictionary(
                kv => kv.Key,
                kv => kv.Value.ToFrozenDictionary(e => e.Key, e => (T)Activator.CreateInstance(e.Value)!, StringComparer.Ordinal),
                StringComparer.Ordinal);
        }
        return new DefTable<T>(map.ToFrozenDictionary(StringComparer.Ordinal), protos);
    }
}

public static class CardRegistry
{
    private static readonly Lazy<DefTable<CardDef>> Table = new(() => DefDiscovery.Build<CardDef>(d => d.Id));

    public static DefTable<CardDef> Defs => Table.Value;

    public static CardDef Get(string id) => Defs.Get(id);

    public static bool TryGet(string id, out CardDef def) => Defs.TryGet(id, out def);

    public static IReadOnlyList<string> AllIds => Defs.AllIds;
}

public static class MonsterRegistry
{
    private static readonly Lazy<DefTable<MonsterDef>> Table = new(() => DefDiscovery.Build<MonsterDef>(d => d.Id));

    public static DefTable<MonsterDef> Defs => Table.Value;

    public static MonsterDef Get(string id) => Defs.Get(id);

    public static bool TryGet(string id, out MonsterDef def) => Defs.TryGet(id, out def);

    public static IReadOnlyList<string> AllIds => Defs.AllIds;
}

public static class EncounterRegistry
{
    private static readonly Lazy<DefTable<EncounterDef>> Table = new(() => DefDiscovery.Build<EncounterDef>(d => d.Id));

    public static DefTable<EncounterDef> Defs => Table.Value;

    public static EncounterDef Get(string id) => Defs.Get(id);

    public static bool TryGet(string id, out EncounterDef def) => Defs.TryGet(id, out def);

    public static IReadOnlyList<string> AllIds => Defs.AllIds;
}

public static class PowerRegistry
{
    private sealed class Entry
    {
        public Entry(Type type, Func<PowerModel> factory)
        {
            Type = type;
            Factory = factory;
        }

        public Type Type { get; }

        public Func<PowerModel> Factory { get; }
    }

    private static readonly Lazy<FrozenDictionary<string, Entry>> Table = new(BuildTable);

    private static FrozenDictionary<string, Entry> BuildTable()
    {
        var map = new Dictionary<string, Entry>(StringComparer.Ordinal);
        foreach (var type in DefDiscovery.ConcreteSubclassesOf<PowerModel>())
        {
            var ctor = type.GetConstructor(Type.EmptyTypes)!;
            Func<PowerModel> factory = () => (PowerModel)ctor.Invoke(null);
            var id = factory().Id;
            if (!map.TryAdd(id, new Entry(type, factory)))
            {
                throw new InvalidOperationException($"Duplicate power id '{id}': {map[id].Type.FullName} and {type.FullName}");
            }
        }
        return map.ToFrozenDictionary(StringComparer.Ordinal);
    }

    private static readonly Lazy<(FrozenCopies? Copies, FrozenDictionary<Type, Entry> Entries)> Copies = new(() =>
    {
        var copies = FrozenCopies.Build<PowerModel>(t => ((PowerModel)Activator.CreateInstance(t)!).Id, GameVersions.Default, Table.Value.ContainsKey);
        var entries = new Dictionary<Type, Entry>();
        foreach (var t in copies?.ByVersion.Values.SelectMany(m => m.Values).Distinct() ?? Enumerable.Empty<Type>())
        {
            var ctor = t.GetConstructor(Type.EmptyTypes)!;
            entries[t] = new Entry(t, () => (PowerModel)ctor.Invoke(null));
        }
        return (copies, entries.ToFrozenDictionary());
    });

    private static Entry EntryOf(string id)
    {
        var (copies, entries) = Copies.Value;
        if (copies?.ForCurrent(id) is { } t)
        {
            return entries[t];
        }
        return Table.Value.TryGetValue(id, out var e) ? e : throw new KeyNotFoundException($"No power registered with id '{id}'");
    }

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray();

    public static PowerModel Create(string id) => EntryOf(id).Factory();

    public static Type TypeOf(string id) => EntryOf(id).Type;

    /// <summary>The frozen copies of powers (null when there are none).</summary>
    public static FrozenCopies? FrozenCopies => Copies.Value.Copies;
}

public sealed class ModelTable<T> where T : AbstractModel
{
    private sealed class Entry
    {
        public Entry(Type type, Func<T> factory)
        {
            Type = type;
            Factory = factory;
        }

        public Type Type { get; }

        public Func<T> Factory { get; }
    }

    private readonly FrozenDictionary<string, Entry> _byId;
    private readonly string[] _ids;
    private readonly FrozenCopies? _copies;
    private readonly FrozenDictionary<Type, Entry>? _copyEntries;

    private ModelTable(FrozenDictionary<string, Entry> byId, FrozenCopies? copies)
    {
        _byId = byId;
        _ids = byId.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray();
        _copies = copies;
        if (copies != null)
        {
            var entries = new Dictionary<Type, Entry>();
            foreach (var t in copies.ByVersion.Values.SelectMany(m => m.Values).Distinct())
            {
                var ctor = t.GetConstructor(Type.EmptyTypes)!;
                entries[t] = new Entry(t, () => (T)ctor.Invoke(null));
            }
            _copyEntries = entries.ToFrozenDictionary();
        }
    }

    public int Count => _ids.Length;

    public IReadOnlyList<string> AllIds => _ids;

    public bool Contains(string id) => _byId.ContainsKey(id);

    /// <summary>The frozen copies of this table (null when there are none).</summary>
    public FrozenCopies? FrozenCopies => _copies;

    private Entry EntryOf(string id)
    {
        if (_copies?.ForCurrent(id) is { } t)
        {
            return _copyEntries![t];
        }
        return _byId.TryGetValue(id, out var e) ? e : throw new KeyNotFoundException($"No {typeof(T).Name} registered with id '{id}'");
    }

    public T Create(string id) => EntryOf(id).Factory();

    public Type TypeOf(string id) => EntryOf(id).Type;

    /// <summary>The current type of <paramref name="id"/> and every frozen copy's type (caches keyed by model type must
    /// cover all of them, whichever version first fills them).</summary>
    public IEnumerable<Type> AllTypesOf(string id)
    {
        if (_byId.TryGetValue(id, out var e))
        {
            yield return e.Type;
        }
        if (_copies == null)
        {
            yield break;
        }
        foreach (var map in _copies.ByVersion.Values)
        {
            if (map.TryGetValue(id, out var t))
            {
                yield return t;
            }
        }
    }

    public static ModelTable<T> Build(Func<T, string> idOf, string gameVersion = GameVersions.Default)
    {
        var map = new Dictionary<string, Entry>(StringComparer.Ordinal);
        foreach (var type in DefDiscovery.ConcreteSubclassesOf<T>(gameVersion))
        {
            var ctor = type.GetConstructor(Type.EmptyTypes)!;
            Func<T> factory = () => (T)ctor.Invoke(null);
            var id = idOf(factory());
            if (string.IsNullOrEmpty(id))
            {
                throw new InvalidOperationException($"{type.FullName} has an empty id");
            }
            if (!map.TryAdd(id, new Entry(type, factory)))
            {
                throw new InvalidOperationException($"Duplicate {typeof(T).Name} id '{id}': {map[id].Type.FullName} and {type.FullName}");
            }
        }
        var copies = FrozenCopies.Build<T>(t => idOf((T)Activator.CreateInstance(t)!), gameVersion, map.ContainsKey);
        return new ModelTable<T>(map.ToFrozenDictionary(StringComparer.Ordinal), copies);
    }
}

public static class RelicRegistry
{
    private static readonly Lazy<ModelTable<RelicModel>> Table = new(() => ModelTable<RelicModel>.Build(m => m.Id));

    public static ModelTable<RelicModel> Models => Table.Value;

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.AllIds;

    public static RelicModel Create(string id) => Table.Value.Create(id);

    public static Type TypeOf(string id) => Table.Value.TypeOf(id);
}

public static class PotionRegistry
{
    private static readonly Lazy<ModelTable<PotionModel>> Table = new(() => ModelTable<PotionModel>.Build(m => m.Id));

    public static ModelTable<PotionModel> Models => Table.Value;

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.AllIds;

    public static PotionModel Create(string id) => Table.Value.Create(id);

    public static Type TypeOf(string id) => Table.Value.TypeOf(id);
}

public static class OrbRegistry
{
    private static readonly Lazy<ModelTable<OrbModel>> Table = new(() => ModelTable<OrbModel>.Build(m => m.Id));

    public static ModelTable<OrbModel> Models => Table.Value;

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.AllIds;

    public static OrbModel Create(string id) => Table.Value.Create(id);

    public static Type TypeOf(string id) => Table.Value.TypeOf(id);
}

public static class EnchantmentRegistry
{
    private static readonly Lazy<ModelTable<EnchantmentModel>> Table = new(() => ModelTable<EnchantmentModel>.Build(m => m.Id));

    public static ModelTable<EnchantmentModel> Models => Table.Value;

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.AllIds;

    public static EnchantmentModel Create(string id) => Table.Value.Create(id);

    public static Type TypeOf(string id) => Table.Value.TypeOf(id);
}

public static class AfflictionRegistry
{
    private static readonly Lazy<ModelTable<AfflictionModel>> Table = new(() => ModelTable<AfflictionModel>.Build(m => m.Id));

    public static ModelTable<AfflictionModel> Models => Table.Value;

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.AllIds;

    public static AfflictionModel Create(string id) => Table.Value.Create(id);

    public static Type TypeOf(string id) => Table.Value.TypeOf(id);
}

public static class ModifierRegistry
{
    private static readonly Lazy<ModelTable<ModifierModel>> Table = new(() => ModelTable<ModifierModel>.Build(m => m.Id));

    public static ModelTable<ModifierModel> Models => Table.Value;

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.AllIds;

    public static ModifierModel Create(string id) => Table.Value.Create(id);

    public static Type TypeOf(string id) => Table.Value.TypeOf(id);
}

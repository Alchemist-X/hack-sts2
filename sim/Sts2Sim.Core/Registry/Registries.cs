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
    /// Environment variable that sets this process's rules version, the fallback of <see cref="Current"/> outside a
    /// <see cref="Use"/> scope (e.g. <c>STS2SIM_GAME_VERSION=0.111.0 sts2train eval ...</c> evaluates an old checkpoint on the
    /// v0.111.0 rules path of this sim). Unset or empty = <see cref="Default"/>. Read once, at first use; an unknown
    /// version fails loudly. Like <see cref="Use"/>, it changes only the rules keyed on the version: the registries (card,
    /// relic, monster definitions) stay <see cref="Default"/>'s, so content that changed without a version switch plays
    /// as in <see cref="Default"/>.
    /// </summary>
    public const string ProcessRulesEnvVar = "STS2SIM_GAME_VERSION";

    /// <summary>This process's rules version: <see cref="ProcessRulesEnvVar"/>, else <see cref="Default"/>.</summary>
    public static readonly string ProcessRules = ParseProcessRules(Environment.GetEnvironmentVariable(ProcessRulesEnvVar));

    /// <summary>The value of <see cref="ProcessRulesEnvVar"/> -> a known version ("v0.111.0" and "0.111.0" both accepted).</summary>
    public static string ParseProcessRules(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return Default;
        }
        var v = value.Trim();
        if (v.StartsWith('v') || v.StartsWith('V'))
        {
            v = v[1..];
        }
        if (!IsKnown(v))
        {
            throw new ArgumentException(
                $"{ProcessRulesEnvVar}={value}: unknown game version (known: {string.Join(", ", Known)})");
        }
        if (!string.Equals(v, Default, StringComparison.Ordinal))
        {
            Console.Error.WriteLine($"sts2sim: rules version {v} ({ProcessRulesEnvVar}; registries {Default})");
        }
        return v;
    }

    /// <summary>
    /// The rules version new runs, combats and ad-hoc RNGs default to (<see cref="RunConfig.GameVersion"/>,
    /// <see cref="Random.Rng.ReseededShuffle"/>, map and event lists): <see cref="ProcessRules"/> (= <see cref="Default"/>
    /// unless <see cref="ProcessRulesEnvVar"/> is set), unless a <see cref="Use"/> scope on this async flow says otherwise
    /// (v0.111.0 goldens and old-corpus replays). The registries stay <see cref="Default"/>'s (process-wide): only rules
    /// keyed on the version follow the scope.
    /// </summary>
    public static string Current => CurrentOverride.Value ?? ProcessRules;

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
        var exclusive = type.GetCustomAttribute<VersionExclusiveAttribute>(false);
        return exclusive is null || string.Equals(exclusive.GameVersion, gameVersion, StringComparison.Ordinal);
    }
}

public sealed class DefTable<T> where T : class
{
    private readonly FrozenDictionary<string, T> _byId;
    private readonly string[] _ids;

    internal DefTable(FrozenDictionary<string, T> byId)
    {
        _byId = byId;
        _ids = byId.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray();
    }

    public int Count => _ids.Length;

    public IReadOnlyList<string> AllIds => _ids;

    public T Get(string id) => _byId.TryGetValue(id, out var def)
        ? def
        : throw new KeyNotFoundException($"No {typeof(T).Name} registered with id '{id}'");

    public bool TryGet(string id, out T def)
    {
        if (_byId.TryGetValue(id, out var found))
        {
            def = found;
            return true;
        }
        def = null!;
        return false;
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
        return new DefTable<T>(map.ToFrozenDictionary(StringComparer.Ordinal));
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

    public static int Count => Table.Value.Count;

    public static IReadOnlyList<string> AllIds => Table.Value.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray();

    public static PowerModel Create(string id) => Table.Value.TryGetValue(id, out var e)
        ? e.Factory()
        : throw new KeyNotFoundException($"No power registered with id '{id}'");

    public static Type TypeOf(string id) => Table.Value[id].Type;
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

    private ModelTable(FrozenDictionary<string, Entry> byId)
    {
        _byId = byId;
        _ids = byId.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray();
    }

    public int Count => _ids.Length;

    public IReadOnlyList<string> AllIds => _ids;

    public bool Contains(string id) => _byId.ContainsKey(id);

    public T Create(string id) => _byId.TryGetValue(id, out var e)
        ? e.Factory()
        : throw new KeyNotFoundException($"No {typeof(T).Name} registered with id '{id}'");

    public Type TypeOf(string id) => _byId.TryGetValue(id, out var e)
        ? e.Type
        : throw new KeyNotFoundException($"No {typeof(T).Name} registered with id '{id}'");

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
        return new ModelTable<T>(map.ToFrozenDictionary(StringComparer.Ordinal));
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

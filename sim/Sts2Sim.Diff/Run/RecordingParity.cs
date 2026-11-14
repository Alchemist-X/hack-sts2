using System.IO.Compression;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.Unlocks;
using Sts2Sim.Diff.V2;

namespace Sts2Sim.Diff.Run;

/// <summary>
/// Seed-only parity of a recorded session (recorder folders: states.jsonl, events.jsonl, native/saves/*.save) against the
/// simulator, for characters the sim does not port (v0.113.0 Fool, 2026-11-14). Everything the game derives from the seed,
/// the unlock state and the rng counters in the copied run saves is regenerated and compared: act selection, room lists,
/// relic grab bags, the up_front counter, every act map, Neow's options, and, by importing each recorded save with the
/// player's character replaced by a ported proxy, the room the save resumes into (combat start: monsters, HP, powers,
/// first intents; event ids; treasure relics; post-combat rewards). Character-dependent pieces are labelled
/// NOT_COMPARABLE with the reason. Recordings are never committed: the CLI and the test take the session path.
/// </summary>
public static class RecordingParity
{
    public const string Usage = "usage: Sts2Sim.Diff parity <session-dir> [--report out.json] [--rules 0.113.0[,0.111.0]] [--predict] [-v]";

    public const string Identical = "IDENTICAL";
    public const string Different = "DIFFERENT";
    public const string NotComparable = "NOT_COMPARABLE";

    /// <summary>Ported character used in place of an unported one when a save is imported or a run is generated.</summary>
    public const string ProxyCharacter = "IRONCLAD";

    /// <summary>Potion epoch of <see cref="ProxyCharacter"/> (Models.PotionPools/IroncladPotionPool.cs).</summary>
    public const string ProxyPotionEpoch = "IRONCLAD4_EPOCH";

    /// <summary>
    /// Relics that act on the opening turn with the player's (here: filtered) deck, so the sim's combat-start projection would
    /// come after effects the recorder's round-1 snapshot precedes. WHISPERING_EARRING plays the first turn automatically.
    /// </summary>
    public static readonly IReadOnlySet<string> DeckDrivenRelics = new HashSet<string>(StringComparer.Ordinal) { "WHISPERING_EARRING" };

    private static readonly RelicRarity[] BagRarities = { RelicRarity.Common, RelicRarity.Uncommon, RelicRarity.Rare, RelicRarity.Shop };

    public sealed record Item(string Section, string What, string Rules, string Verdict, string Detail);

    public sealed record SaveFile(string Part, int Seq, string Path, string Text, SavedRun Save);

    public sealed record Rec(string Part, int PartIndex, int Seq, JsonObject Node);

    public sealed class Session
    {
        public string Root { get; init; } = string.Empty;
        public List<string> Parts { get; } = new();
        public List<SaveFile> Saves { get; } = new();
        public List<Rec> States { get; } = new();
        public List<Rec> Events { get; } = new();
        public List<Rec> Actions { get; } = new();
        public string Seed => Saves.Count > 0 ? Saves[0].Save.Rng.Seed : string.Empty;
    }

    // ------------------------------------------------------------------ loading

    public static Session Load(string firstPart)
    {
        string full = System.IO.Path.GetFullPath(firstPart).TrimEnd(System.IO.Path.DirectorySeparatorChar);
        string name = System.IO.Path.GetFileName(full);
        int cut = name.IndexOf("-part", StringComparison.Ordinal);
        string baseName = cut > 0 ? name[..cut] : name;
        string parent = System.IO.Path.GetDirectoryName(full) ?? ".";
        var session = new Session { Root = System.IO.Path.Combine(parent, baseName) };
        var parts = new List<(int Index, string Dir)>();
        foreach (var dir in Directory.EnumerateDirectories(parent))
        {
            string n = System.IO.Path.GetFileName(dir);
            if (n == baseName)
            {
                parts.Add((1, dir));
            }
            else if (n.StartsWith(baseName + "-part", StringComparison.Ordinal) && int.TryParse(n[(baseName.Length + 5)..], out int k))
            {
                parts.Add((k, dir));
            }
        }
        foreach (var (index, dir) in parts.OrderBy(p => p.Index))
        {
            string part = System.IO.Path.GetFileName(dir);
            session.Parts.Add(part);
            foreach (var node in ReadJsonl(dir, "states.jsonl"))
            {
                session.States.Add(new Rec(part, index, node["seq"]!.GetValue<int>(), node));
            }
            foreach (var node in ReadJsonl(dir, "events.jsonl"))
            {
                session.Events.Add(new Rec(part, index, node["seq"]!.GetValue<int>(), node));
            }
            foreach (var node in ReadJsonl(dir, "actions.jsonl"))
            {
                session.Actions.Add(new Rec(part, index, node["seq"]!.GetValue<int>(), node));
            }
            string saves = System.IO.Path.Combine(dir, "native", "saves");
            if (Directory.Exists(saves))
            {
                foreach (var file in Directory.EnumerateFiles(saves, "*.save").OrderBy(f => f, StringComparer.Ordinal))
                {
                    string text = File.ReadAllText(file);
                    int seq = int.Parse(System.IO.Path.GetFileNameWithoutExtension(file), System.Globalization.CultureInfo.InvariantCulture);
                    session.Saves.Add(new SaveFile(part, seq, file, text, RunSaveReader.Read(text)));
                }
            }
        }
        return session;
    }

    private static IEnumerable<JsonObject> ReadJsonl(string dir, string name)
    {
        string path = System.IO.Path.Combine(dir, name);
        TextReader? reader = null;
        if (File.Exists(path))
        {
            reader = new StringReader(ReadShared(path));
        }
        else if (File.Exists(path + ".gz"))
        {
            using var fs = new FileStream(path + ".gz", FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            using var gz = new GZipStream(fs, CompressionMode.Decompress);
            using var sr = new StreamReader(gz);
            reader = new StringReader(sr.ReadToEnd());
        }
        if (reader == null)
        {
            yield break;
        }
        string? line;
        while ((line = reader.ReadLine()) != null)
        {
            if (line.Length == 0)
            {
                continue;
            }
            JsonObject? obj = null;
            try
            {
                obj = JsonNode.Parse(line) as JsonObject;
            }
            catch (JsonException)
            {
                // a line still being written
            }
            if (obj != null)
            {
                yield return obj;
            }
        }
    }

    private static string ReadShared(string path)
    {
        using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        using var sr = new StreamReader(fs);
        return sr.ReadToEnd();
    }

    // ------------------------------------------------------------------ helpers

    private static string? Str(JsonNode? n) => n is JsonValue v && v.TryGetValue(out string? s) ? s : null;

    private static int? Int(JsonNode? n) => n is JsonValue v && v.TryGetValue(out int i) ? i : null;

    public static string StripCat(string? id) => id == null ? string.Empty : RunScreenProjector.StripCategory(id);

    private static UnlockProfile Unlocks(SavedRun save)
    {
        var u = save.Players[0].UnlockState;
        return new UnlockProfile(u.UnlockedEpochs, u.EncountersSeen, u.NumberOfRuns);
    }

    // Since fool/int (UnlockProfile.FoolContentComplete) every registered character, the Fool included, is simulated as
    // itself (GenerateRunStart, ProxySave); the Ironclad proxy remains only for a Fool run generated on v0.111.0 rules (the
    // negative control: the Fool does not exist there).
    private static bool CharacterPorted(string characterId) =>
        (CharacterRegistry.TryGet(characterId, out _) && (UnlockProfile.FoolContentComplete || characterId != CardPools.FoolCharacterId))
        || characterId == StartingDecks.IroncladCharacterId;

    private static bool CharacterPorted(string characterId, string rules) =>
        CharacterPorted(characterId) && (GameVersions.IsV0113(rules) || characterId != CardPools.FoolCharacterId);

    /// <summary>First save of the run: no visited coordinate beyond the start, act 0, nothing pre-finished.</summary>
    public static SaveFile? RunStartSave(Session s) => s.Saves.FirstOrDefault(f => f.Save.CurrentActIndex == 0 && f.Save.PreFinishedRoom == null && f.Save.VisitedMapCoords.Count <= 1);

    // ------------------------------------------------------------------ run start

    public static RunState GenerateRunStart(SavedRun save, string rules)
    {
        var player = save.Players[0];
        bool ported = CharacterPorted(player.CharacterId, rules);
        string character = ported ? player.CharacterId : ProxyCharacter;
        // The recorded profile as it is (a Fool run has FOOL1_EPOCH revealed); a proxied run (the Fool on v0.111.0 rules)
        // gets it with the Fool locked, since v0.111.0 has no Fool.
        var config = new RunConfig(save.Rng.Seed, character, save.Ascension)
        {
            Unlocks = ported ? Unlocks(save) : Unlocks(save).WithFoolUnlocked(false),
            Content = ContentFilter.All,
            GameVersion = rules
        };
        using (GameVersions.Use(rules))
        {
            return RunLoop.CreateForNewRun(config);
        }
    }

    public static List<Item> CheckRunStart(Session s, string rules)
    {
        var items = new List<Item>();
        var start = RunStartSave(s);
        if (start == null)
        {
            items.Add(new Item("run_start", "run-start save", rules, NotComparable, "no floor-0 save in the session"));
            return items;
        }
        var save = start.Save;
        RunState rs;
        try
        {
            rs = GenerateRunStart(save, rules);
        }
        catch (Exception ex) when (ex is NotImplementedException or NotSupportedException or KeyNotFoundException or InvalidOperationException)
        {
            items.Add(new Item("run_start", "generate", rules, NotComparable, ex.GetType().Name + ": " + ex.Message));
            return items;
        }
        string acts = string.Join(",", save.Acts.Select(a => a.Id));
        string simActs = string.Join(",", rs.Acts.Select(a => a.Def.Id));
        items.Add(Cmp("run_start", "act selection", rules, acts, simActs));
        for (int a = 0; a < save.Acts.Count && a < rs.Acts.Count; a++)
        {
            var o = save.Acts[a].Rooms;
            var r = rs.Acts[a].Rooms;
            items.Add(Cmp("rooms", $"act {a + 1} ancient", rules, o.AncientId ?? "", r.AncientId ?? ""));
            items.Add(Cmp("rooms", $"act {a + 1} boss", rules, o.BossId ?? "", r.Boss?.Id ?? ""));
            items.Add(Cmp("rooms", $"act {a + 1} second boss", rules, o.SecondBossId ?? "", r.SecondBoss?.Id ?? ""));
            items.Add(CmpList("rooms", $"act {a + 1} normal encounters", rules, o.NormalEncounterIds, r.normalEncounters.Select(e => e.Id).ToList()));
            items.Add(CmpList("rooms", $"act {a + 1} elite encounters", rules, o.EliteEncounterIds, r.eliteEncounters.Select(e => e.Id).ToList()));
            items.Add(CmpList("rooms", $"act {a + 1} events", rules, o.EventIds, r.events.ToList()));
        }
        if (save.Rng.Rngs.TryGetValue(RunRngSet.StreamName(RunRngType.UpFront), out var up))
        {
            items.Add(Cmp("run_start", "up_front counter after run start", rules, up.Counter.ToString(System.Globalization.CultureInfo.InvariantCulture),
                rs.Rng.UpFront.Counter.ToString(System.Globalization.CultureInfo.InvariantCulture)));
        }
        foreach (var (rarity, ids) in save.SharedRelicGrabBag.RelicIdLists.OrderBy(p => p.Key))
        {
            items.Add(CmpList("relic_bags", $"shared bag {rarity}", rules, ids, rs.SharedRelicGrabBag?.GetDequeContents(rarity).ToList() ?? new List<string>()));
        }
        bool ported = CharacterPorted(save.Players[0].CharacterId, rules);
        var simPlayer = rs.Players[0];
        foreach (var (rarity, ids) in save.Players[0].RelicGrabBag.RelicIdLists.OrderBy(p => p.Key))
        {
            if (!ported)
            {
                items.Add(new Item("relic_bags", $"player bag {rarity}", rules, NotComparable, $"{save.Players[0].CharacterId} does not exist on {rules} rules (run generated as {ProxyCharacter})"));
                continue;
            }
            items.Add(CmpList("relic_bags", $"player bag {rarity}", rules, ids, simPlayer.RelicGrabBag?.GetDequeContents(rarity).ToList() ?? new List<string>()));
        }
        items.AddRange(CheckStartingPlayer(save, simPlayer, rules, ported));
        // Maps: every act whose saved_map the session holds (the first save in that act).
        for (int a = 0; a < rs.Acts.Count; a++)
        {
            var mapSave = s.Saves.FirstOrDefault(f => f.Save.CurrentActIndex == a && f.Save.Acts.Count > a && f.Save.Acts[a].SavedMap != null);
            if (mapSave == null)
            {
                items.Add(new Item("map", $"act {a + 1} map", rules, NotComparable, "no save in this act (the recording did not reach it)"));
                continue;
            }
            items.Add(CompareMap(rs, a, mapSave.Save.Acts[a].SavedMap!, rules, System.IO.Path.GetFileName(mapSave.Path)));
        }
        // Neow reads the profile (Kaleidoscope's IsAllowedAtNeow counts the unlocked characters, the Fool included) and the
        // player (character-dependent IsAllowedAtNeow): the run carries the recorded profile and the real character.
        if (!ported)
        {
            items.Add(new Item("neow", "Neow options (relic ids, in order)", rules, NotComparable, $"run generated as {ProxyCharacter}: {save.Players[0].CharacterId} does not exist on {rules} rules"));
            return items;
        }
        items.Add(CheckNeow(s, rs, rules));
        return items;
    }

    /// <summary>The player the run starts with (the floor-0 save, before Neow): deck, relics, HP, gold, potion slots and
    /// potions, against the sim's freshly generated run (CharacterDef + ascension effects).</summary>
    public static IEnumerable<Item> CheckStartingPlayer(SavedRun save, PlayerState sim, string rules, bool ported)
    {
        var o = save.Players[0];
        string who = $"starting {o.CharacterId}";
        if (!ported)
        {
            yield return new Item("run_start", who + " player", rules, NotComparable, $"run generated as {ProxyCharacter}");
            yield break;
        }
        static string Card(string id, bool upgraded) => upgraded ? id + "+" : id;
        yield return CmpList("run_start", who + " deck", rules, o.Deck.Select(c => Card(c.Id, c.CurrentUpgradeLevel > 0)).ToList(),
            sim.Deck.Select(c => Card(c.Id, c.IsUpgraded)).ToList());
        yield return CmpList("run_start", who + " relics", rules, o.Relics.Select(r => r.Id).ToList(), sim.Relics.Select(r => r.Id).ToList());
        yield return Cmp("run_start", who + " hp / max hp", rules, $"{o.CurrentHp}/{o.MaxHp}", $"{sim.CurrentHp}/{sim.MaxHp}");
        yield return Cmp("run_start", who + " gold", rules, o.Gold.ToString(System.Globalization.CultureInfo.InvariantCulture), sim.Gold.ToString(System.Globalization.CultureInfo.InvariantCulture));
        yield return Cmp("run_start", who + " potion slots", rules, o.MaxPotionSlotCount.ToString(System.Globalization.CultureInfo.InvariantCulture), sim.MaxPotionCount.ToString(System.Globalization.CultureInfo.InvariantCulture));
        yield return CmpList("run_start", who + " potions", rules, o.Potions.Select(p => p.Id).ToList(), sim.PotionSlots.Where(p => p != null).Select(p => p!.Id).ToList());
    }

    public static Item CompareMap(RunState rs, int actIndex, SavedActMapData saved, string rules, string source)
    {
        ActMap map;
        using (GameVersions.Use(rules))
        {
            rs.CurrentActIndex = actIndex;
            map = rs.Act.Def.CreateMap(rs, replaceTreasureWithElites: false);
        }
        var oracle = RunOracleState.ToSerializable(saved);
        var sim = SerializableActMap.FromActMap(map);
        string what = $"act {actIndex + 1} map ({oracle.Points.Count} points, {rs.Act.Def.Id}, from {source})";
        string? diff = MapDiff(oracle, sim);
        return diff == null
            ? new Item("map", what, rules, Identical, $"{oracle.Points.Count} points, {oracle.Points.Sum(p => p.ChildCoords?.Count ?? 0)} edges, boss {Fmt(oracle.BossPoint.Coord)}, start {Fmt(oracle.StartingPoint.Coord)}")
            : new Item("map", what, rules, Different, diff);
    }

    private static string Fmt(MapCoord c) => $"({c.col},{c.row})";

    private static string FmtPoint(SerializableMapPoint p) => $"({p.Coord.col},{p.Coord.row}) {p.PointType}";

    public static string? MapDiff(SerializableActMap oracle, SerializableActMap sim)
    {
        var diffs = new List<string>();
        if (!oracle.BossPoint.Coord.Equals(sim.BossPoint.Coord) || oracle.BossPoint.PointType != sim.BossPoint.PointType)
        {
            diffs.Add($"boss point oracle {FmtPoint(oracle.BossPoint)} sim {FmtPoint(sim.BossPoint)}");
        }
        if (!oracle.StartingPoint.Coord.Equals(sim.StartingPoint.Coord) || oracle.StartingPoint.PointType != sim.StartingPoint.PointType)
        {
            diffs.Add($"start point oracle {FmtPoint(oracle.StartingPoint)} sim {FmtPoint(sim.StartingPoint)}");
        }
        if ((oracle.SecondBossPoint == null) != (sim.SecondBossPoint == null))
        {
            diffs.Add($"second boss point oracle {(oracle.SecondBossPoint == null ? "none" : FmtPoint(oracle.SecondBossPoint))} sim {(sim.SecondBossPoint == null ? "none" : FmtPoint(sim.SecondBossPoint))}");
        }
        var o = oracle.Points.ToDictionary(p => p.Coord);
        var m = sim.Points.ToDictionary(p => p.Coord);
        foreach (var p in oracle.Points.OrderBy(p => p.Coord.row).ThenBy(p => p.Coord.col))
        {
            if (!m.TryGetValue(p.Coord, out var q))
            {
                diffs.Add($"node {FmtPoint(p)} missing in sim");
                continue;
            }
            if (p.PointType != q.PointType)
            {
                diffs.Add($"node ({p.Coord.col},{p.Coord.row}) type oracle {p.PointType} sim {q.PointType}");
            }
            var oc = (p.ChildCoords ?? new List<MapCoord>()).OrderBy(c => c.col).ThenBy(c => c.row).Select(Fmt);
            var sc = (q.ChildCoords ?? new List<MapCoord>()).OrderBy(c => c.col).ThenBy(c => c.row).Select(Fmt);
            if (!oc.SequenceEqual(sc))
            {
                diffs.Add($"edges from ({p.Coord.col},{p.Coord.row}) oracle [{string.Join(" ", oc)}] sim [{string.Join(" ", sc)}]");
            }
        }
        foreach (var q in sim.Points.OrderBy(p => p.Coord.row).ThenBy(p => p.Coord.col))
        {
            if (!o.ContainsKey(q.Coord))
            {
                diffs.Add($"node {FmtPoint(q)} only in sim");
            }
        }
        if (diffs.Count == 0)
        {
            return null;
        }
        return $"{diffs.Count} differences; first: {diffs[0]}" + (diffs.Count > 1 ? "; next: " + string.Join("; ", diffs.Skip(1).Take(4)) : string.Empty);
    }

    public static Item CheckNeow(Session s, RunState rs, string rules)
    {
        var rec = s.States.FirstOrDefault(r => Str(r.Node["state"]?["event"]?["event_id"]) == "NEOW" && r.Node["state"]?["event"]?["options"] is JsonArray { Count: > 1 });
        if (rec == null)
        {
            return new Item("neow", "Neow options", rules, NotComparable, "no recorded Neow option screen");
        }
        var oracle = ((JsonArray)rec.Node["state"]!["event"]!["options"]!).Select(o => Str(o?["relic_id"]) ?? Str(o?["text_key"]) ?? "?").ToList();
        List<string> sim;
        using (GameVersions.Use(rules))
        {
            var ev = EventRegistry.Create(Neow.EventId);
            ev.BeginEvent(rs, rs.Players[0], isPreFinished: false);
            sim = ev.CurrentOptions.Select(o => o.RelicId ?? o.TextKey).ToList();
        }
        var item = CmpList("neow", "Neow options (relic ids, in order)", rules, oracle, sim);
        return item with { Detail = item.Detail + $"; IsAllowedAtNeow evaluated on the real {rs.Players[0].CharacterId} player with the recorded profile" };
    }

    // ------------------------------------------------------------------ per-save room parity (v0.113.0 import)

    /// <summary>The save text with an unported character replaced by <see cref="ProxyCharacter"/> and unported cards, relics and potions dropped.</summary>
    public static string ProxySave(string text, out List<string> dropped)
    {
        dropped = new List<string>();
        var root = JsonNode.Parse(text)!.AsObject();
        foreach (var p in root["players"]!.AsArray())
        {
            var player = p!.AsObject();
            string cid = StripCat(Str(player["character_id"]));
            if (!CharacterPorted(cid))
            {
                player["character_id"] = "CHARACTER." + ProxyCharacter;
                dropped.Add("character " + cid);
                // The character potion pool is gated by the character's 4th epoch (v0.113.0 Models.PotionPools/FoolPotionPool.cs
                // GetUnlockedPotions, IroncladPotionPool.cs likewise; Ironclad4Epoch gates nothing else). When the real character's
                // pool is locked, lock the proxy's too so potion rolls see the same pool (shared only).
                if (player["unlock_state"]?["unlocked_epochs"] is JsonArray epochs
                    && !epochs.Any(e => Str(e) == cid + "4_EPOCH"))
                {
                    for (int i = epochs.Count - 1; i >= 0; i--)
                    {
                        if (Str(epochs[i]) == ProxyPotionEpoch)
                        {
                            epochs.RemoveAt(i);
                            dropped.Add("epoch " + ProxyPotionEpoch + " (" + cid + "4_EPOCH locked: empty character potion pool)");
                        }
                    }
                }
            }
            Filter(player["deck"] as JsonArray, n =>
            {
                string id = StripCat(Str(n?["id"]));
                bool ok = CardRegistry.TryGet(id, out var def) && def is not UnportedCardDef;
                if (ok && n?["enchantment"] is JsonObject e && !EnchantmentRegistry.Models.Contains(StripCat(Str(e["id"]))))
                {
                    ok = false;
                }
                return ok;
            }, "card", dropped);
            Filter(player["relics"] as JsonArray, n => RelicRegistry.Models.Contains(StripCat(Str(n?["id"]))) && !DeckDrivenRelics.Contains(StripCat(Str(n?["id"]))), "relic", dropped);
            Filter(player["potions"] as JsonArray, n => PotionRegistry.Models.Contains(StripCat(Str(n?["id"]))), "potion", dropped);
        }
        return root.ToJsonString();
    }

    private static void Filter(JsonArray? arr, Func<JsonNode?, bool> keep, string kind, List<string> dropped)
    {
        if (arr == null)
        {
            return;
        }
        for (int i = arr.Count - 1; i >= 0; i--)
        {
            if (!keep(arr[i]))
            {
                dropped.Add(kind + " " + StripCat(Str(arr[i]?["id"])));
                arr.RemoveAt(i);
            }
        }
    }

    private static Rec? EventAfter(Session s, SaveFile f, string entry) =>
        s.Events.FirstOrDefault(e => e.Part == f.Part && e.Seq > f.Seq && Str(e.Node["entry"]) == entry);

    private static Rec? StateAfter(Session s, SaveFile f, Func<JsonObject, bool> pred, int? beforeSeq = null) =>
        s.States.FirstOrDefault(r => r.Part == f.Part && r.Seq > f.Seq && (beforeSeq == null || r.Seq < beforeSeq) && r.Node["state"] is JsonObject st && pred(st));

    private static Rec? NextSaveEvent(Session s, SaveFile f) => EventAfter(s, f, "run_saved");

    public static List<Item> CheckSaves(Session s)
    {
        var items = new List<Item>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var f in s.Saves)
        {
            var save = f.Save;
            string where = $"act {save.CurrentActIndex + 1} floor-save {System.IO.Path.GetFileName(f.Part)}/{System.IO.Path.GetFileName(f.Path)}";
            string key = save.CurrentActIndex + ":" + string.Join(";", save.VisitedMapCoords.Select(Fmt)) + ":" + (save.PreFinishedRoom?.RoomType.ToString() ?? "-");
            if (!seen.Add(key))
            {
                continue; // the same save point re-written by a reload (a new recorder part)
            }
            if (save.PreFinishedRoom == null && save.VisitedMapCoords.Count == 0)
            {
                continue;
            }
            RunSim sim;
            List<string> dropped;
            try
            {
                string text = ProxySave(f.Text, out dropped);
                var proxied = RunSaveReader.Read(text);
                var reasons = RunImporter.CheckSupported(proxied, ImportOptions.Default);
                if (reasons.Count > 0)
                {
                    items.Add(new Item("rooms_entered", where, GameVersions.V0113, NotComparable, "import: " + string.Join("; ", reasons)));
                    continue;
                }
                sim = RunSim.FromSave(proxied, ImportOptions.Default);
            }
            catch (Exception ex) when (ex is not OutOfMemoryException)
            {
                items.Add(new Item("rooms_entered", where, GameVersions.V0113, NotComparable, "import/resume failed: " + ex.GetType().Name + ": " + ex.Message));
                continue;
            }
            string proxyNote = dropped.Count == 0 ? string.Empty : $" [proxy: dropped {dropped.Count}: {string.Join(",", dropped.Take(6))}{(dropped.Count > 6 ? ",..." : "")}]";
            if (save.PreFinishedRoom is { RoomType: RoomType.Monster or RoomType.Elite or RoomType.Boss })
            {
                try
                {
                    items.AddRange(CheckRewards(s, f, sim, where, proxyNote).ToList());
                }
                catch (Exception ex) when (ex is not OutOfMemoryException)
                {
                    items.Add(new Item("rewards", where + " rewards", GameVersions.V0113, NotComparable, "sim rewards failed: " + ex.GetType().Name + ": " + ex.Message));
                }
                continue;
            }
            if (save.PreFinishedRoom != null)
            {
                continue; // ancient exit: the next save covers the map step
            }
            var entered = EventAfter(s, f, "room_entered");
            var nextSave = NextSaveEvent(s, f);
            if (entered == null || (nextSave != null && entered.Seq > nextSave.Seq))
            {
                items.Add(new Item("rooms_entered", where, GameVersions.V0113, NotComparable, "no room_entered event after the save in this part"));
                continue;
            }
            string oracleRoom = Str(entered.Node["data"]?["room_type"]) + " " + StripCat(Str(entered.Node["data"]?["room_model_id"]));
            var room = RoomStack.CurrentRoom(sim.State);
            string simRoom = room == null ? "<none>" : room.RoomType + " " + (room.ModelId ?? "");
            var point = save.Acts[save.CurrentActIndex].SavedMap?.Points.FirstOrDefault(p => p.Coord.Equals(save.VisitedMapCoords[^1]));
            string pointType = point?.Type.ToString() ?? (save.VisitedMapCoords[^1].row == 0 ? "Ancient" : "?");
            items.Add(Cmp("rooms_entered", $"{where} {pointType} ({save.VisitedMapCoords[^1].col},{save.VisitedMapCoords[^1].row}) room", GameVersions.V0113, oracleRoom.Trim(), simRoom.Trim(), proxyNote));
            try
            {
                if (room is CombatRoom)
                {
                    items.Add(CheckCombatStart(s, f, sim, where, proxyNote, nextSave?.Seq));
                    items.AddRange(CheckFirstTurn(s, f, sim, where, nextSave?.Seq).ToList());
                }
                else if (room is TreasureRoom)
                {
                    items.Add(CheckTreasure(s, f, sim, where, nextSave?.Seq));
                }
                else if (room is MerchantRoom)
                {
                    items.AddRange(CheckShop(s, f, sim, where, nextSave?.Seq).ToList());
                }
                else if (room?.RoomType == RoomType.Event)
                {
                    items.Add(CheckEventOptions(s, f, sim, where, proxyNote, nextSave?.Seq));
                }
            }
            catch (Exception ex) when (ex is not OutOfMemoryException)
            {
                items.Add(new Item("rooms_entered", where + " room contents", GameVersions.V0113, NotComparable, "sim projection failed: " + ex.GetType().Name + ": " + ex.Message));
            }
        }
        return items;
    }

    private static string RenderEnemy(string id, int combatId, int hp, int maxHp, int block, IEnumerable<string> powers, IEnumerable<string> intents)
        => $"{combatId}:{id} {hp}/{maxHp} b{block} [{string.Join(",", powers)}] {string.Join(", ", intents)}";

    public static string RenderRecordedIntent(JsonNode? i)
    {
        string type = Str(i?["type"]) ?? "?";
        string label = Str(i?["label"]) ?? string.Empty;
        if (type.StartsWith("Attack", StringComparison.Ordinal) && label.Length > 0)
        {
            var parts = label.Replace('×', 'x').Split('x');
            return parts.Length == 2 ? $"{type} {parts[0]}x{parts[1]}" : $"{type} {parts[0]}x1";
        }
        return type;
    }

    public static string RenderSimIntent(IntentProjection i) => i.AttackValue is int v ? $"{i.Type} {v}x{i.AttackTimes ?? 1}" : i.Type;

    /// <summary>
    /// Enemies as the player sees them (SimProjector.Project without its strict display-amount gaps: powers use
    /// PlayerView.DisplayAmountToPlayer, e.g. WITHERING_PRESENCE_POWER's CardsLeft).
    /// </summary>
    public static List<string> RenderSimEnemies(CombatState cs)
    {
        var targets = MonsterLifecycle.PlayerCreatures(cs);
        var list = new List<string>();
        foreach (var m in cs.Monsters.Where(m => m.IsEnemy && m.IsAlive).OrderBy(m => m.CombatId))
        {
            var intents = new List<string>();
            if (m.HasAi && m.Ai.NextMove is { } move)
            {
                foreach (var intent in move.Intents)
                {
                    intents.Add(RenderSimIntent(SimProjector.Intent(cs, m, intent, targets)));
                }
            }
            var powers = m.Powers.Where(p => PlayerView.IsVisibleToPlayer(cs, p)).Select(p => $"{p.Id}={PlayerView.DisplayAmountToPlayer(cs, p)}").OrderBy(x => x, StringComparer.Ordinal);
            list.Add(RenderEnemy(m.MonsterId, m.CombatId, m.CurrentHp, m.MaxHp, m.Block, powers, intents));
        }
        return list;
    }

    private static readonly HashSet<string> PlayerInputKinds = new(StringComparer.Ordinal) { "play_card", "use_potion", "end_turn", "discard_potion" };

    public static Item CheckCombatStart(Session s, SaveFile f, RunSim sim, string where, string proxyNote, int? beforeSeq)
    {
        var room = (CombatRoom)RoomStack.CurrentRoom(sim.State)!;
        string what = $"{where} combat start {room.Encounter.Id}";
        // Oracle snapshot: the last round-1 snapshot before the first card play / potion use (events stream) or player
        // input: the sim projects after the player-side turn start (e.g. PLATING_POWER's round-1 block, RAMPART_POWER's
        // ally block), and WHISPERING_EARRING plays turn 1 from the deck before any input. Without one, the first snapshot.
        bool earring = f.Save.Players[0].Relics.Any(r => DeckDrivenRelics.Contains(r.Id));
        int? limit = beforeSeq;
        var firstInput = s.Actions.FirstOrDefault(a => a.Part == f.Part && a.Seq > f.Seq && (limit == null || a.Seq < limit)
            && PlayerInputKinds.Contains(Str(a.Node["action"]?["kind"]) ?? string.Empty));
        var firstPlay = s.Events.FirstOrDefault(e => e.Part == f.Part && e.Seq > f.Seq && (limit == null || e.Seq < limit)
            && Str(e.Node["entry"]) is "card_play_started" or "potion_used");
        int cut = new[] { firstInput?.Seq, firstPlay?.Seq, limit }.Where(x => x != null).Select(x => x!.Value).DefaultIfEmpty(int.MaxValue).Min();
        bool Round1(JsonObject st) => st["battle"] is JsonObject b && Int(b["round"]) == 1;
        var first = StateAfter(s, f, Round1, beforeSeq);
        var last = s.States.LastOrDefault(r => r.Part == f.Part && r.Seq > f.Seq && r.Seq < cut && r.Node["state"] is JsonObject st && Round1(st));
        var rec = last ?? first;
        if (rec == null)
        {
            return new Item("combat_start", what, GameVersions.V0113, NotComparable, "no recorded round-1 battle snapshot");
        }
        if (sim.State.Combat == null)
        {
            return new Item("combat_start", what, GameVersions.V0113, NotComparable, "sim did not start the combat after loading the save");
        }
        var oracle = ((JsonArray)rec.Node["state"]!["battle"]!["enemies"]!).Select(e =>
        {
            string eid = Str(e!["entity_id"]) ?? "?";
            int us = eid.LastIndexOf('_');
            string mid = us > 0 && int.TryParse(eid[(us + 1)..], out _) ? eid[..us] : eid;
            var powers = (e["status"] as JsonArray ?? new JsonArray()).Select(p => $"{Str(p!["id"])}={Int(p["amount"])}").OrderBy(x => x, StringComparer.Ordinal);
            var intents = (e["intents"] as JsonArray ?? new JsonArray()).Select(RenderRecordedIntent);
            return RenderEnemy(mid, Int(e["combat_id"]) ?? -1, Int(e["hp"]) ?? -1, Int(e["max_hp"]) ?? -1, Int(e["block"]) ?? -1, powers, intents);
        }).ToList();
        var simList = RenderSimEnemies(sim.State.Combat);
        bool playPhase = rec.Node["state"]?["battle"]?["is_play_phase"]?.GetValue<bool>() == true;
        string snap = (last != null ? "last round-1 snapshot before the first card play or input" : "first round-1 snapshot")
            + $", trigger {Str(rec.Node["trigger"])}, is_play_phase {playPhase.ToString().ToLowerInvariant()}" + (earring ? ", WHISPERING_EARRING (turn 1 auto-played) dropped from the proxy" : "");
        var item = CmpList("combat_start", what, GameVersions.V0113, oracle, simList, proxyNote);
        return item with { Detail = item.Detail + $" (recorded state seq {rec.Seq}: {snap})" };
    }

    /// <summary>
    /// The player's first turn of a recorded fight, at the same snapshot as <see cref="CheckCombatStart"/>: hand (ids in hand
    /// order, "+" = upgraded), energy / max energy, HP, block, draw / discard / exhaust counts and the player's visible
    /// powers (PlayerView display amounts). Arrow slots are not in the 0.4.x recordings (NOT_COMPARABLE); IMPALED_POWER's
    /// recorded amount on an enemy is its hit counter and is compared in the enemy rows.
    /// </summary>
    public static IEnumerable<Item> CheckFirstTurn(Session s, SaveFile f, RunSim sim, string where, int? beforeSeq)
    {
        var room = (CombatRoom)RoomStack.CurrentRoom(sim.State)!;
        string what = $"{where} first turn {room.Encounter.Id}";
        int? limit = beforeSeq;
        var firstInput = s.Actions.FirstOrDefault(a => a.Part == f.Part && a.Seq > f.Seq && (limit == null || a.Seq < limit)
            && PlayerInputKinds.Contains(Str(a.Node["action"]?["kind"]) ?? string.Empty));
        var firstPlay = s.Events.FirstOrDefault(e => e.Part == f.Part && e.Seq > f.Seq && (limit == null || e.Seq < limit)
            && Str(e.Node["entry"]) is "card_play_started" or "potion_used");
        int cut = new[] { firstInput?.Seq, firstPlay?.Seq, limit }.Where(x => x != null).Select(x => x!.Value).DefaultIfEmpty(int.MaxValue).Min();
        var rec = s.States.LastOrDefault(r => r.Part == f.Part && r.Seq > f.Seq && r.Seq < cut && r.Node["state"] is JsonObject st
            && st["battle"] is JsonObject b && Int(b["round"]) == 1 && st["player"]?["hand"] is JsonArray { Count: > 0 });
        if (rec == null || sim.State.Combat == null)
        {
            yield return new Item("first_turn", what, GameVersions.V0113, NotComparable, rec == null ? "no recorded round-1 snapshot with a drawn hand before the first input" : "sim did not start the combat");
            yield break;
        }
        if (f.Save.Players[0].Relics.Any(r => DeckDrivenRelics.Contains(r.Id)))
        {
            // WHISPERING_EARRING (+1 energy; turn 1 is played automatically) is dropped from the imported save, so the sim's
            // turn 1 is not the recorded one (the recorded hand is taken after the auto-play started).
            yield return new Item("first_turn", what, GameVersions.V0113, NotComparable,
                "WHISPERING_EARRING owned: turn 1 is auto-played in the game and the relic is dropped from the import (DeckDrivenRelics)");
            yield break;
        }
        var op = rec.Node["state"]!["player"]!;
        var p = sim.State.Players[0];
        string Card(string id, bool up) => up ? id + "+" : id;
        var oHand = ((JsonArray)op["hand"]!).Select(c => Card(StripCat(Str(c?["id"])), c?["is_upgraded"]?.GetValue<bool>() == true)).ToList();
        var mHand = p.Hand.Cards.Select(c => Card(c.Id, c.IsUpgraded)).ToList();
        string note = $" (recorded state seq {rec.Seq}, trigger {Str(rec.Node["trigger"])})";
        yield return CmpList("first_turn", what + " hand", GameVersions.V0113, oHand, mHand, note);
        yield return Cmp("first_turn", what + " energy/max", GameVersions.V0113, $"{Int(op["energy"])}/{Int(op["max_energy"])}", $"{p.Energy}/{(int)Hook.ModifyMaxEnergy(sim.State.Combat, p, p.BaseMaxEnergy)}", note);
        yield return Cmp("first_turn", what + " hp/max block", GameVersions.V0113, $"{Int(op["hp"])}/{Int(op["max_hp"])} b{Int(op["block"])}", $"{p.CurrentHp}/{p.MaxHp} b{p.Block}", note);
        yield return Cmp("first_turn", what + " pile counts draw/discard/exhaust", GameVersions.V0113,
            $"{Int(op["draw_pile_count"])}/{Int(op["discard_pile_count"])}/{Int(op["exhaust_pile_count"])}", $"{p.DrawPile.Count}/{p.DiscardPile.Count}/{p.ExhaustPile.Count}", note);
        var oPow = (op["status"] as JsonArray ?? new JsonArray()).Select(x => $"{Str(x?["id"])}={Int(x?["amount"])}").OrderBy(x => x, StringComparer.Ordinal).ToList();
        var mPow = p.Powers.Where(x => PlayerView.IsVisibleToPlayer(sim.State.Combat, x)).Select(x => $"{x.Id}={PlayerView.DisplayAmountToPlayer(sim.State.Combat, x)}").OrderBy(x => x, StringComparer.Ordinal).ToList();
        yield return CmpList("first_turn", what + " player powers", GameVersions.V0113, oPow, mPow, note);
        yield return new Item("first_turn", what + " arrow slots", GameVersions.V0113, NotComparable,
            $"not recorded by recorder 0.4.x; sim {p.Arrows.Count} slot(s): {string.Join(",", p.Arrows.Select(a => a.Status))}");
    }

    public static Item CheckTreasure(Session s, SaveFile f, RunSim sim, string where, int? beforeSeq)
    {
        var rec = StateAfter(s, f, st => st["treasure"] is JsonObject t && t["relics"] is JsonArray { Count: > 0 }, beforeSeq);
        var room = (TreasureRoom)RoomStack.CurrentRoom(sim.State)!;
        // Open the chest the way the player does (RunAction legal set) to get the sim's relic.
        var open = sim.LegalActions().Where(a => a.Kind == RunActionKind.OpenChest).ToList();
        if (open.Count > 0 && room.CurrentRelicIds == null)
        {
            sim.Step(open[0]);
        }
        var simIds = room.CurrentRelicIds?.ToList() ?? new List<string>();
        if (rec == null)
        {
            return new Item("treasure", where + " treasure relic", GameVersions.V0113, NotComparable, $"no recorded opened chest; sim [{string.Join(",", simIds)}]");
        }
        var oracle = ((JsonArray)rec.Node["state"]!["treasure"]!["relics"]!).Select(r => StripCat(Str(r?["id"]) ?? Str(r?["relic_id"]) ?? Str(r))).ToList();
        return CmpList("treasure", where + " treasure relic", GameVersions.V0113, oracle, simIds,
            "; the relic is pulled from the player grab bag, which holds Fool relics (comparable when the pull is a shared relic and the bag order matched)");
    }

    public static IEnumerable<Item> CheckShop(Session s, SaveFile f, RunSim sim, string where, int? beforeSeq)
    {
        var room = RoomStack.CurrentRoom(sim.State) as MerchantRoom;
        var entries = room?.Inventory?.AllEntries.ToList() ?? new List<MerchantEntry>();
        string simShop = RunScreenProjector.Shop(sim.State, room).ToJsonString();
        var rec = StateAfter(s, f, st => st["shop"] is JsonObject, beforeSeq);
        if (rec?.Node["state"]?["shop"] is JsonObject shop && shop["section_error"] == null)
        {
            yield return new Item("shop", where + " shop screen", GameVersions.V0113, NotComparable, "recorded " + shop.ToJsonString() + " ; sim " + simShop + " (screen comparison not automated)");
        }
        else if (rec != null)
        {
            yield return new Item("shop", where + " shop screen", GameVersions.V0113, NotComparable, "recorder shop section failed: " + Str(rec.Node["state"]?["shop"]?["section_error"]));
        }
        // The game's own floor history (floor_summary event = Runs.History player_stats) lists the offered relics, potions
        // and cards of a merchant floor and what was bought; gold_spent prices the purchases.
        var summary = s.Events.FirstOrDefault(e => e.Part == f.Part && e.Seq > f.Seq && (beforeSeq == null || e.Seq < beforeSeq) && Str(e.Node["entry"]) == "floor_summary");
        var stats = summary?.Node["data"]?["player_stats"] is JsonArray { Count: > 0 } ps ? ps[0] as JsonObject : null;
        if (stats == null)
        {
            yield return new Item("shop", where + " shop offers", GameVersions.V0113, NotComparable, "no floor_summary for the merchant floor; sim " + simShop);
            yield break;
        }
        List<string> Ids(string key, string field) => (stats[key] as JsonArray ?? new JsonArray()).Select(x => StripCat(field.Length == 0 ? Str(x) : Str(x?[field]) ?? Str(x?["card"]?["id"]))).ToList();
        var simRelics = entries.OfType<MerchantRelicEntry>().Select(e => e.Model?.Id ?? "?").ToList();
        var simPotions = entries.OfType<MerchantPotionEntry>().Select(e => e.Model?.Id ?? "?").ToList();
        var simColorless = entries.OfType<MerchantCardEntry>().Where(e => e.CreationResult != null && MerchantCardEntry.IsColorless(e.CreationResult.Card)).Select(e => e.CreationResult!.Card.Id).ToList();
        var oRelics = Ids("relic_choices", "choice");
        var oPotions = Ids("potion_choices", "choice");
        var oCards = Ids("card_choices", "card");
        var oColorless = oCards.Where(id => CardPools.PoolOf(id)?.IsColorless == true).ToList();
        string order = " (history lists bought relics first: compared as sorted sets)";
        yield return CmpList("shop", where + " shop relics", GameVersions.V0113, oRelics.OrderBy(x => x, StringComparer.Ordinal).ToList(), simRelics.OrderBy(x => x, StringComparer.Ordinal).ToList(),
            order + $"; oracle order [{string.Join(",", oRelics)}] sim order [{string.Join(",", simRelics)}]; relics pull from the player grab bag (Fool-emulated order matched at run start)");
        yield return CmpList("shop", where + " shop potions", GameVersions.V0113, oPotions, simPotions);
        yield return CmpList("shop", where + " shop colorless cards", GameVersions.V0113, oColorless, simColorless);
        var simCharacter = entries.OfType<MerchantCardEntry>().Where(e => e.CreationResult != null && !MerchantCardEntry.IsColorless(e.CreationResult.Card)).Select(e => e.CreationResult!.Card.Id).ToList();
        // The floor history lists the cards NOT bought in card_choices and the bought ones in cards_gained.
        var oCharacter = oCards.Concat(Ids("cards_gained", "id").Where(id => !oCards.Contains(id))).Where(id => CardPools.PoolOf(id)?.IsColorless != true).ToList();
        yield return CmpList("shop", where + " shop character cards", GameVersions.V0113, oCharacter.OrderBy(x => x, StringComparer.Ordinal).ToList(), simCharacter.OrderBy(x => x, StringComparer.Ordinal).ToList(),
            $" (floor history order is not the shelf order: compared as sorted sets); oracle order [{string.Join(",", oCharacter)}] sim shelf [{string.Join(",", simCharacter)}]");
        // Prices: gold_spent against the sim prices of what was bought.
        var bought = new List<string>();
        int known = 0;
        foreach (var id in Ids("bought_relics", ""))
        {
            var e = entries.OfType<MerchantRelicEntry>().FirstOrDefault(x => x.Model?.Id == id);
            known += e?.GetCost(sim.State) ?? 0;
            bought.Add($"{id} {(e == null ? "?" : e.GetCost(sim.State).ToString(System.Globalization.CultureInfo.InvariantCulture))}");
        }
        foreach (var id in Ids("bought_potions", ""))
        {
            var e = entries.OfType<MerchantPotionEntry>().FirstOrDefault(x => x.Model?.Id == id);
            known += e?.GetCost(sim.State) ?? 0;
            bought.Add($"{id} {(e == null ? "?" : e.GetCost(sim.State).ToString(System.Globalization.CultureInfo.InvariantCulture))}");
        }
        var removal = entries.OfType<MerchantCardRemovalEntry>().FirstOrDefault();
        if ((stats["cards_removed"] as JsonArray)?.Count > 0 && removal != null)
        {
            known += removal.GetCost(sim.State);
            bought.Add($"card removal {removal.GetCost(sim.State)}");
        }
        var gained = Ids("cards_gained", "id");
        var unpriced = new List<string>();
        foreach (var id in gained)
        {
            var e = entries.OfType<MerchantCardEntry>().FirstOrDefault(x => x.CreationResult?.Card.Id == id);
            if (e != null)
            {
                known += e.GetCost(sim.State);
                bought.Add($"{id} {e.GetCost(sim.State)}");
            }
            else
            {
                unpriced.Add(id);
            }
        }
        int spent = Int(stats["gold_spent"]) ?? -1;
        string what = where + " shop prices (gold_spent vs sim prices of the purchases)";
        if (unpriced.Count == 0)
        {
            yield return Cmp("shop", what, GameVersions.V0113, spent.ToString(System.Globalization.CultureInfo.InvariantCulture), known.ToString(System.Globalization.CultureInfo.InvariantCulture), $" [{string.Join(", ", bought)}]");
        }
        else
        {
            var onSale = entries.OfType<MerchantCardEntry>().Where(e => e.IsOnSale && e.CreationResult != null).Select(e => e.GetCost(sim.State)).ToList();
            yield return new Item("shop", what, GameVersions.V0113, NotComparable,
                $"gold_spent {spent}; sim-priced purchases {known} [{string.Join(", ", bought)}]; residual {spent - known} for purchases the sim shop does not offer [{string.Join(",", unpriced)}] (sim on-sale card price(s): {string.Join(",", onSale)})");
        }
        if (!((stats["cards_removed"] as JsonArray)?.Count > 0))
        {
            yield return new Item("shop", where + " shop card removal price", GameVersions.V0113, NotComparable,
                $"not bought, so no recorded price; sim {removal?.GetCost(sim.State).ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none"}");
        }
    }

    public static Item CheckEventOptions(Session s, SaveFile f, RunSim sim, string where, string proxyNote, int? beforeSeq)
    {
        var rec = StateAfter(s, f, st => st["event"] is JsonObject e && e["options"] is JsonArray { Count: > 0 }, beforeSeq);
        var ev = RunLegalActionGenerator.CurrentEvent(sim.State);
        var simOpts = ev == null ? new List<string>() : ev.CurrentOptions.Select(o => o.RelicId ?? o.TextKey).ToList();
        if (rec == null)
        {
            return new Item("event_options", where + " event options " + ev?.Id, GameVersions.V0113, NotComparable, "no recorded event options");
        }
        var oracle = ((JsonArray)rec.Node["state"]!["event"]!["options"]!).Select(o => Str(o?["relic_id"]) ?? Str(o?["text_key"]) ?? "?").ToList();
        return CmpList("event_options", where + " event options " + ev?.Id, GameVersions.V0113, oracle, simOpts,
            proxyNote + "; options can depend on the player's deck, relics, gold and character");
    }

    public static IEnumerable<Item> CheckRewards(Session s, SaveFile f, RunSim sim, string where, string proxyNote)
    {
        // Recorded: the first rewards screen after the last battle snapshot preceding this save.
        var lastBattle = s.States.LastOrDefault(r => r.Part == f.Part && r.Seq < f.Seq && r.Node["state"]?["battle"] != null);
        var rec = s.States.FirstOrDefault(r => r.Part == f.Part && r.Seq > (lastBattle?.Seq ?? f.Seq) && r.Node["state"]?["rewards"] is JsonObject);
        string enc = StripCat(f.Save.PreFinishedRoom?.EncounterId);
        string what = $"{where} rewards after {enc}";
        if (rec == null)
        {
            yield return new Item("rewards", what, GameVersions.V0113, NotComparable, "no recorded rewards screen");
            yield break;
        }
        var oracle = ((JsonArray)rec.Node["state"]!["rewards"]!["items"]!).Select(i => i!.AsObject()).ToList();
        var simItems = RunScreenProjector.Rewards(RunLegalActionGenerator.TopRewards(sim.State))["items"]!.AsArray().Select(i => i!.AsObject()).ToList();
        string Render(JsonObject o, bool recorded)
        {
            string t = Str(o["type"]) ?? "?";
            return t switch
            {
                "gold" => "gold " + (recorded ? Int(o["gold_amount"]) : Int(o["gold"])),
                "potion" => "potion " + StripCat(recorded ? Str(o["potion_id"]) ?? Str(o["potion"]?["id"]) : Str(o["potion_id"])),
                "relic" => "relic " + StripCat(recorded ? Str(o["relic_id"]) ?? Str(o["relic"]?["id"]) : Str(o["relic_id"])),
                "card" => "card [" + string.Join(",", (o["cards"] as JsonArray ?? new JsonArray()).Select(c => StripCat(Str(c?["id"])) + ((recorded ? c?["is_upgraded"] : c?["upgraded"])?.GetValue<bool>() == true ? "+" : ""))) + "]",
                _ => t
            };
        }
        var o = oracle.Select(x => Render(x, true)).ToList();
        var epochs = f.Save.Players[0].UnlockState.UnlockedEpochs;
        string cid = f.Save.Players[0].CharacterId;
        bool potionsComparable = CharacterPorted(cid) || !epochs.Contains(cid + "4_EPOCH");
        // The recorder's rewards snapshot can omit rows (v0.113.0 boss rewards: the 100-gold row is missing while
        // reward_taken records it); add taken offers of a type the snapshot lacks, before the next save.
        var next = s.Events.FirstOrDefault(e => e.Part == f.Part && e.Seq > f.Seq && Str(e.Node["entry"]) == "run_saved");
        string? added = null;
        foreach (var a in s.Actions.Where(a => a.Part == f.Part && a.Seq > f.Seq && (next == null || a.Seq < next.Seq)))
        {
            if (Str(a.Node["action"]?["kind"]) != "reward_taken" || a.Node["action"]?["params"]?["offer"] is not JsonObject offer)
            {
                continue;
            }
            string row = Str(offer["reward_type"]) switch
            {
                "gold_reward" => "gold " + Int(offer["amount"]),
                "potion_reward" => "potion " + StripCat(Str(offer["potion_id"])),
                "relic_reward" => "relic " + StripCat(Str(offer["relic_id"])),
                _ => string.Empty
            };
            if (row.Length > 0 && !o.Contains(row))
            {
                o.Insert(row.StartsWith("gold", StringComparison.Ordinal) ? 0 : Math.Max(0, o.Count - 1), row);
                added = (added == null ? "" : added + ", ") + row;
            }
        }
        if (added != null)
        {
            proxyNote += $"; oracle rows from reward_taken (missing in the snapshot): {added}";
        }
        var m = simItems.Select(x => Render(x, false)).ToList();
        if (!potionsComparable)
        {
            o = o.Select(x => x.StartsWith("potion ", StringComparison.Ordinal) ? "potion <" + cid + " pool unlocked: not compared>" : x).ToList();
            m = m.Select(x => x.StartsWith("potion ", StringComparison.Ordinal) ? "potion <" + cid + " pool unlocked: not compared>" : x).ToList();
        }
        yield return CmpList("rewards", what + " (gold / potion / relic / card offers in order)", GameVersions.V0113, o, m, proxyNote
            + $" (recorded state seq {rec.Seq}); a pre-finished combat save reloads into regenerated rewards");
    }

    // ------------------------------------------------------------------ comparison helpers

    private static Item Cmp(string section, string what, string rules, string oracle, string sim, string note = "")
        => string.Equals(oracle, sim, StringComparison.Ordinal)
            ? new Item(section, what, rules, Identical, oracle + note)
            : new Item(section, what, rules, Different, $"oracle '{oracle}' sim '{sim}'{note}");

    private static Item CmpList(string section, string what, string rules, IReadOnlyList<string> oracle, IReadOnlyList<string> sim, string note = "")
    {
        var o = oracle.Select(StripCat).ToList();
        var m = sim.Select(StripCat).ToList();
        if (o.SequenceEqual(m, StringComparer.Ordinal))
        {
            return new Item(section, what, rules, Identical, $"{o.Count} items [{string.Join(", ", o.Take(12))}{(o.Count > 12 ? ", ..." : "")}]{note}");
        }
        int i = 0;
        while (i < o.Count && i < m.Count && o[i] == m[i])
        {
            i++;
        }
        string a = i < o.Count ? o[i] : "<end>";
        string b = i < m.Count ? m[i] : "<end>";
        return new Item(section, what, rules, Different,
            $"first difference at index {i}: oracle '{a}' sim '{b}'; oracle ({o.Count}) [{string.Join(", ", o)}] sim ({m.Count}) [{string.Join(", ", m)}]{note}");
    }

    // ------------------------------------------------------------------ predictions (for recordings still being written)

    /// <summary>
    /// From the session's last save: leave the current event / rewards to the map, then for each legal next map point,
    /// what the sim says the room will be (combat: enemies, HP, powers, first intents). Lets a still-running recording be
    /// checked when the player gets there.
    /// </summary>
    public static List<string> PredictNext(Session s)
    {
        var lines = new List<string>();
        var f = s.Saves.LastOrDefault();
        if (f == null)
        {
            return lines;
        }
        RunSim sim;
        using (GameVersions.Use(GameVersions.V0113))
        {
            sim = RunSim.FromSave(RunSaveReader.Read(ProxySave(f.Text, out _)), ImportOptions.Default);
            for (int guard = 0; guard < 20 && sim.Phase != RunPhase.Map; guard++)
            {
                var legal = sim.LegalActions();
                var leave = legal.FirstOrDefault(a => a.Kind is RunActionKind.LeaveEvent or RunActionKind.ProceedRewards or RunActionKind.LeaveRestSite or RunActionKind.LeaveShop);
                if (leave == default && !legal.Any(a => a.Kind == RunActionKind.Travel))
                {
                    lines.Add($"predict: cannot reach the map from {System.IO.Path.GetFileName(f.Path)} (phase {sim.Phase})");
                    return lines;
                }
                if (leave == default)
                {
                    break;
                }
                sim.Step(leave);
            }
            foreach (var travel in sim.LegalActions().Where(a => a.Kind == RunActionKind.Travel))
            {
                var next = sim.Clone();
                next.Step(travel);
                var rs = next.State;
                var room = RoomStack.CurrentRoom(rs);
                var coord = rs.VisitedMapCoords.Count > 0 ? rs.VisitedMapCoords[^1] : default;
                string body = room is CombatRoom cr && rs.Combat != null
                    ? cr.Encounter.Id + " " + string.Join(" | ", RenderSimEnemies(rs.Combat))
                    : room == null ? "<none>" : room.RoomType + " " + (room.ModelId ?? "");
                lines.Add($"predict from {System.IO.Path.GetFileName(f.Path)} (act {rs.CurrentActIndex + 1}, asc {rs.Ascension}): ({coord.col},{coord.row}) -> {body}");
            }
        }
        return lines;
    }

    // ------------------------------------------------------------------ entry points

    public static List<Item> CheckAll(Session s, IEnumerable<string> rulesVersions)
    {
        var items = new List<Item>();
        foreach (var rules in rulesVersions)
        {
            items.AddRange(CheckRunStart(s, rules));
        }
        using (GameVersions.Use(GameVersions.V0113))
        {
            items.AddRange(CheckSaves(s));
        }
        return items;
    }

    public static int RunMain(string[] args)
    {
        string? input = null;
        string? report = null;
        bool verbose = false;
        bool predict = false;
        var rules = new List<string> { GameVersions.V0113, GameVersions.V0111 };
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--report" when i + 1 < args.Length:
                    report = args[++i];
                    break;
                case "--rules" when i + 1 < args.Length:
                    rules = args[++i].Split(',', StringSplitOptions.RemoveEmptyEntries).ToList();
                    break;
                case "--predict":
                    predict = true;
                    break;
                case "-v":
                case "--verbose":
                    verbose = true;
                    break;
                default:
                    if (input == null && !args[i].StartsWith('-'))
                    {
                        input = args[i];
                        break;
                    }
                    Console.Error.WriteLine(Usage);
                    return 2;
            }
        }
        if (input == null)
        {
            Console.Error.WriteLine(Usage);
            return 2;
        }
        var session = Load(input);
        var items = CheckAll(session, rules);
        Console.WriteLine($"parity {session.Root}: seed {session.Seed}, {session.Parts.Count} parts, {session.Saves.Count} saves, {session.States.Count} states");
        foreach (var g in items.GroupBy(i => (i.Section, i.Rules)))
        {
            Console.WriteLine($"  {g.Key.Section} [{g.Key.Rules}]: identical {g.Count(x => x.Verdict == Identical)}, different {g.Count(x => x.Verdict == Different)}, not comparable {g.Count(x => x.Verdict == NotComparable)}");
        }
        foreach (var item in items.Where(i => verbose || i.Verdict != Identical))
        {
            Console.WriteLine($"  {item.Verdict} [{item.Rules}] {item.Section} | {item.What} | {item.Detail}");
        }
        if (predict)
        {
            foreach (var line in PredictNext(session))
            {
                Console.WriteLine("  " + line);
            }
        }
        if (report != null)
        {
            var arr = new JsonArray();
            foreach (var item in items)
            {
                arr.Add(new JsonObject { ["section"] = item.Section, ["what"] = item.What, ["rules"] = item.Rules, ["verdict"] = item.Verdict, ["detail"] = item.Detail });
            }
            var root = new JsonObject { ["session"] = session.Root, ["seed"] = session.Seed, ["parts"] = new JsonArray(session.Parts.Select(p => (JsonNode?)p).ToArray()), ["items"] = arr };
            File.WriteAllText(report, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
        }
        return 0;
    }
}

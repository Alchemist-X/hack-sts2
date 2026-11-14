namespace Sts2Sim.Diff.V2;

public sealed class G3Prepared
{
    public required JsonObject Bundle { get; init; }

    public string OriginalGameMode { get; init; } = "standard";

    public List<string> DroppedAttempts { get; } = new();

    public string? TruncatedAt { get; set; }

    public string? TruncationReason { get; set; }

    public int SegmentsInBundle { get; init; }

    public int ResolvedHandPicks { get; set; }

    /// <summary>Rest-site upgrade selects the player backed out of (cancelled SMITH), dropped as no-ops.</summary>
    public int DroppedCancelledRestSelects { get; set; }

    public int ReorderedHandSelects { get; set; }

    /// <summary>Shop purchases recovered from the floor summary where the recorder logged no shop actions (recorder 0.4.0).</summary>
    public int SynthesizedShopActions { get; set; }

    public int DroppedFinalHp { get; set; }

    /// <summary>E3 anchor resume: segments after which the chain breaks (truncated at an unresolved decision).</summary>
    public HashSet<string> ChainBreakAfter { get; } = new(StringComparer.Ordinal);

    public List<string> TruncatedSegments { get; } = new();
}

public sealed class G3RunResult
{
    public required string Lineage { get; init; }

    public required string File { get; init; }

    public string GameVersion { get; init; } = BundleRunner.UnknownVersion;

    public string Character { get; init; } = string.Empty;

    public int Ascension { get; init; }

    public string GameMode { get; init; } = "standard";

    public string? RecordedResult { get; init; }

    public int? RecordedFloor { get; init; }

    public G3Prepared? Prepared { get; init; }

    public List<SegmentResult> Segments { get; } = new();

    public Dictionary<string, BundleSegment> SegmentById { get; } = new(StringComparer.Ordinal);

    public string? Error { get; set; }

    public G3Loop.Counters Counters { get; } = new();

    public bool ResumeAtAnchors { get; init; }

    /// <summary>E3 --save-check: per chained segment with a save anchor, the RunExporter.Describe lines that differ.</summary>
    public List<(string Segment, List<string> Diff)> SaveCheck { get; } = new();
}

public static class G3Replay
{
    public const string Usage = "usage: Sts2Sim.Diff g3 <bundle-dir-or-file> [--report out.json] [--versions v0.111.0|all] [--anchors|--anchors-every|--save-check] [-v|--verbose]";

    public static readonly IReadOnlySet<string> SaveAnchorKinds = new HashSet<string>(StringComparer.Ordinal) { "room_entry", "ancient_exit", "combat_exit" };

    /// <summary>
    /// <paramref name="keepSaveAnchors"/> (E3 <c>--anchors</c>): keep each segment's save anchor (R1 room_entry /
    /// combat_exit copies) so that <see cref="G3Loop.Run"/> can resume there after a divergence, and truncate a segment at an
    /// unresolved decision without dropping the rest of the run (the chain breaks after it).
    /// </summary>
    public static G3Prepared Prepare(JsonObject source, bool keepSaveAnchors = false)
    {
        var bundle = source.DeepClone().AsObject();
        string mode = bundle["game_mode"]?.GetValue<string>() ?? "standard";
        bool noModifiers = bundle["modifiers"] is not JsonArray mods || mods.Count == 0;
        if (mode == "custom" && noModifiers)
        {
            bundle["game_mode"] = "standard";
        }
        var segments = bundle["segments"]!.AsArray();
        var maxAttempt = new Dictionary<string, int>(StringComparer.Ordinal);
        foreach (var s in segments)
        {
            string key = AttemptKey(s!.AsObject());
            int attempt = s["attempt"]?.GetValue<int>() ?? 1;
            maxAttempt[key] = Math.Max(maxAttempt.TryGetValue(key, out int m) ? m : 0, attempt);
        }
        var prepared = new G3Prepared { Bundle = bundle, OriginalGameMode = mode, SegmentsInBundle = segments.Count };
        var kept = new JsonArray();
        var saveAnchorIds = new HashSet<string>(StringComparer.Ordinal);
        if (keepSaveAnchors && bundle["anchors"] is JsonArray allAnchors)
        {
            foreach (var a in allAnchors)
            {
                if (a?["kind"]?.GetValue<string>() is { } kind && SaveAnchorKinds.Contains(kind) && a["id"]?.GetValue<string>() is { } aid)
                {
                    saveAnchorIds.Add(aid);
                }
            }
        }
        bool first = true;
        var resumedKeys = new HashSet<string>(StringComparer.Ordinal);
        foreach (var node in segments)
        {
            var s = node!.AsObject();
            string key = AttemptKey(s);
            int attempt = s["attempt"]?.GetValue<int>() ?? 1;
            string id = s["id"]?.GetValue<string>() ?? "?";
            bool resumedEarlier = attempt < maxAttempt[key] && ResumedAfterChoice(segments, s, maxAttempt[key]);
            if ((attempt < maxAttempt[key] && !resumedEarlier) || SupersededByResume(segments, s))
            {
                prepared.DroppedAttempts.Add(id);
                continue;
            }
            if (resumedEarlier)
            {
                resumedKeys.Add(key);
            }
            else if (attempt == maxAttempt[key] && resumedKeys.Contains(key) && s["kind"]?.GetValue<string>() == SegmentKinds.Room
                && s["decisions"] is JsonArray resumedDs && resumedDs.All(x => x?["action"]?["type"]?.GetValue<string>() == V2Action.EventProceed))
            {
                // the reloaded attempt only repeats the proceed the kept attempt already ends with
                prepared.DroppedAttempts.Add(id);
                continue;
            }
            var copy = s.DeepClone().AsObject();
            string? saveAnchor = copy["start_anchor"]?.GetValue<string>();
            copy.Remove("start");
            copy.Remove("start_anchor");
            copy.Remove("end_anchor");
            if (!first && saveAnchor != null && saveAnchorIds.Contains(saveAnchor))
            {
                copy["start_anchor"] = saveAnchor;
            }
            if (first)
            {
                copy["start"] = new JsonObject { ["from"] = AnchorLoader.FromSeed, ["content"] = "all", ["neow"] = true };
                if (BundleRunner.RulesVersionFor(bundle["game_version"]?.GetValue<string>() ?? "") == Sts2Sim.Core.Registry.GameVersions.V0113
                    && FirstSaveRef(source) is { } unlockRef)
                {
                    // v0.113.0: the run's unlock state (epochs gate the Fool's card / relic / potion pools, FoolCardPool.cs:122-136)
                    // is the recording's own, read from its first native save (players[0].unlock_state), not UnlockProfile.All.
                    copy["start"]!["unlock_ref"] = unlockRef;
                }
                first = false;
            }
            if (copy["kind"]?.GetValue<string>() == SegmentKinds.Combat && copy["outcome"] is JsonObject outcome && outcome.Remove("final_hp"))
            {
                prepared.DroppedFinalHp++;
            }
            var decisions = copy["decisions"]!.AsArray();
            prepared.SynthesizedShopActions += SynthesizeShopPurchases(copy);
            foreach (var dn in decisions)
            {
                if (copy["kind"]?.GetValue<string>() == SegmentKinds.Combat && dn?["pre_state"]?["select"] is JsonObject sel)
                {
                    var cands = new JsonArray();
                    foreach (var c in (sel["candidates"] as JsonArray) ?? new JsonArray())
                    {
                        cands.Add(new JsonObject { ["id"] = c?["id"]?.DeepClone(), ["upgraded"] = c?["upgraded"]?.DeepClone() });
                    }
                    dn["pre_state"]!["select"] = new JsonObject { ["kind"] = sel["kind"]?.DeepClone(), ["candidates"] = cands };
                    if (ReorderHandSelect(dn as JsonObject))
                    {
                        prepared.ReorderedHandSelects++;
                    }
                }
                if (dn?["action"] is JsonObject act && act["type"]?.GetValue<string>() == V2Action.RewardTake
                    && act["reward_type"] is JsonValue rt && rt.TryGetValue(out string? rtype) && rtype != null && rtype.EndsWith("_reward", StringComparison.Ordinal))
                {
                    act["reward_type"] = rtype[..^"_reward".Length];
                }
            }
            for (int i = decisions.Count - 1; i >= 0; i--)
            {
                if (IsCancelledRestSelect(decisions[i] as JsonObject))
                {
                    decisions.RemoveAt(i);
                    prepared.DroppedCancelledRestSelects++;
                }
            }
            for (int i = 0; i + 1 < decisions.Count; i++)
            {
                if (ResolveHandPick(decisions[i] as JsonObject, decisions[i + 1] as JsonObject))
                {
                    prepared.ResolvedHandPicks++;
                }
                if (decisions[i]?["oracle"]?["recorded_order"]?.GetValue<string>() == "after_pick"
                    && decisions[i]?["action"]?["type"]?.GetValue<string>() == V2Action.RewardTake
                    && decisions[i + 1]?["action"]?["type"]?.GetValue<string>() is V2Action.CardRewardPick or V2Action.CardRewardSkip
                    && decisions[i + 1]?["pre_state"] is JsonObject before)
                {
                    decisions[i]!["pre_state"] = before.DeepClone();
                }
            }
            int cut = -1;
            for (int i = 0; i < decisions.Count; i++)
            {
                if (decisions[i] is not JsonObject d || d["action"] == null)
                {
                    cut = i;
                    break;
                }
            }
            if (cut >= 0)
            {
                var d = decisions[cut]!.AsObject();
                string why = d["oracle"]?["unresolved_reason"]?.GetValue<string>()
                    ?? d["oracle"]?["status"]?.GetValue<string>()
                    ?? "no action";
                while (decisions.Count > cut)
                {
                    decisions.RemoveAt(decisions.Count - 1);
                }
                copy.Remove("floor_summary");
                copy.Remove("outcome");
                if (keepSaveAnchors)
                {
                    prepared.TruncatedAt ??= $"{id}#{cut}";
                    prepared.TruncationReason ??= "decision_unresolved: " + why;
                    prepared.TruncatedSegments.Add($"{id}#{cut}");
                    prepared.ChainBreakAfter.Add(id);
                    kept.Add(copy);
                    continue;
                }
                prepared.TruncatedAt = $"{id}#{cut}";
                prepared.TruncationReason = "decision_unresolved: " + why;
                kept.Add(copy);
                break;
            }
            kept.Add(copy);
        }
        bundle["segments"] = kept;
        var keptAnchors = new JsonArray();
        if (bundle["anchors"] is JsonArray sourceAnchors)
        {
            foreach (var a in sourceAnchors)
            {
                if (a?["id"]?.GetValue<string>() is { } aid && saveAnchorIds.Contains(aid))
                {
                    keptAnchors.Add(a.DeepClone());
                }
            }
        }
        bundle["anchors"] = keptAnchors;
        return prepared;
    }

    /// <summary>
    /// An earlier attempt of an event room is not a retry when the run was saved after its choice: the game saves when an
    /// Ancient's choice is done (the E3 recorder's ancient_exit anchor), so the reloaded attempt opens on the proceed with the
    /// choice's rewards already in the save (PLRUV49CRFQW floor 18 OROBAS: GLASS_EYE is in the reloaded pre_state). Keep the
    /// earlier attempt; the reloaded proceed is a duplicate (G3Loop drops duplicate proceeds).
    /// </summary>
    public static bool ResumedAfterChoice(JsonArray segments, JsonObject s, int maxAttempt)
    {
        if (s["kind"]?.GetValue<string>() != SegmentKinds.Room || s["room_type"]?.GetValue<string>() != "Event")
        {
            return false;
        }
        string key = AttemptKey(s);
        foreach (var n in segments)
        {
            if (n is not JsonObject o || ReferenceEquals(o, s) || o["kind"]?.GetValue<string>() != SegmentKinds.Room || AttemptKey(o) != key
                || (o["attempt"]?.GetValue<int>() ?? 1) != maxAttempt)
            {
                continue;
            }
            return o["decisions"] is JsonArray ds && ds.Count > 0 && ds[0]?["action"]?["type"]?.GetValue<string>() == V2Action.EventProceed;
        }
        return false;
    }

    private static bool SupersededByResume(JsonArray segments, JsonObject s)
    {
        if (s["phase"]?.GetValue<string>() != "post_combat")
        {
            return false;
        }
        string key = AttemptKey(s);
        for (int i = segments.IndexOf(s) + 1; i < segments.Count; i++)
        {
            var next = segments[i]!.AsObject();
            if (next["kind"]?.GetValue<string>() != SegmentKinds.Room || AttemptKey(next) != key)
            {
                return false;
            }
            if (next["phase"]?.GetValue<string>() == "post_combat_resume")
            {
                return true;
            }
        }
        return false;
    }

    private static string CardKey(JsonNode? c) => (c?["id"]?.GetValue<string>() ?? "?") + (c?["upgraded"] is JsonValue u && u.TryGetValue(out bool up) && up ? "+" : "");

    /// <summary>
    /// recorder_gap: the recorder lists hand-select candidates in UI holder order (<c>NPlayerHand.ActiveHolders</c>,
    /// mod/src/StateBuilder/PassiveStateBuilder.Combat.cs), which can differ from the model hand order the game's
    /// <c>CardSelectCmd.FromHand</c> filters (Commands/CardSelectCmd.cs). When the candidates are a sub-multiset of the
    /// pre_state hand, put them in hand order and remap the pick indices to the same cards.
    /// </summary>
    public static bool ReorderHandSelect(JsonObject? d)
    {
        if (d?["pre_state"]?["select"]?["candidates"] is not JsonArray cands || d["pre_state"]?["player"]?["hand"] is not JsonArray hand || cands.Count < 2)
        {
            return false;
        }
        var c = cands.Select(CardKey).ToList();
        var h = hand.Select(CardKey).ToList();
        var used = new bool[h.Count];
        var handPos = new int[c.Count];
        for (int k = 0; k < c.Count; k++)
        {
            int at = -1;
            for (int j = 0; j < h.Count; j++)
            {
                if (!used[j] && string.Equals(h[j], c[k], StringComparison.Ordinal))
                {
                    at = j;
                    break;
                }
            }
            if (at < 0)
            {
                return false;
            }
            used[at] = true;
            handPos[k] = at;
        }
        var order = Enumerable.Range(0, c.Count).OrderBy(k => handPos[k]).ToList();
        if (order.SequenceEqual(Enumerable.Range(0, c.Count)))
        {
            return false;
        }
        var reordered = new JsonArray(order.Select(k => cands[k]!.DeepClone()).ToArray());
        d["pre_state"]!["select"]!["candidates"] = reordered;
        if (d["action"]?["picks"] is JsonArray picks)
        {
            foreach (var p in picks.OfType<JsonObject>())
            {
                if (p["index"] is JsonValue iv && iv.TryGetValue(out int idx) && idx >= 0 && idx < c.Count)
                {
                    p["index"] = order.IndexOf(idx);
                }
            }
        }
        return true;
    }

    /// <summary>
    /// recorder_gap: a rest-site card select committed with no pick and skipped is the player backing out of SMITH, whose
    /// prefs are Cancelable (Entities.RestSite/SmithRestSiteOption.cs:259-266: no selection -> the option returns false,
    /// so AfterPlayerOptionChosen never fires and the rest site stays open). The recorder still logs the select
    /// (recorded_order before_opener), which the replay would pair with the option chosen next (e.g. HEAL). No-op.
    /// </summary>
    public static bool IsCancelledRestSelect(JsonObject? d)
    {
        return d?["action"] is JsonObject a && a["type"]?.GetValue<string>() == V2Action.Choose
            && a["context"]?.GetValue<string>() == "rest"
            && a["skipped"] is JsonValue sk && sk.TryGetValue(out bool skipped) && skipped
            && (a["picks"] is not JsonArray picks || picks.Count == 0);
    }

    public static bool ResolveHandPick(JsonObject? d, JsonObject? next)
    {
        if (d?["action"] is not JsonObject a || a["type"]?.GetValue<string>() != V2Action.Choose || a["kind"]?.GetValue<string>() != "hand")
        {
            return false;
        }
        if (a["picks"] is not JsonArray picks || picks.Count != 1 || picks[0] is not JsonObject pick)
        {
            return false;
        }
        if (d["pre_state"]?["select"]?["candidates"] is not JsonArray cands || next?["pre_state"]?["player"]?["hand"] is not JsonArray hand)
        {
            return false;
        }
        var c = cands.Select(CardKey).ToList();
        var h = hand.Select(CardKey).ToList();
        if (h.Count != c.Count - 1)
        {
            return false;
        }
        int current = pick["index"] is JsonValue iv && iv.TryGetValue(out int idx) ? idx : -1;
        var matches = new List<int>();
        for (int k = 0; k < c.Count; k++)
        {
            var rest = c.Take(k).Concat(c.Skip(k + 1));
            if (rest.SequenceEqual(h, StringComparer.Ordinal))
            {
                matches.Add(k);
            }
        }
        if (matches.Count == 0 || matches.Contains(current))
        {
            return false;
        }
        if (pick["card_id"]?.GetValue<string>() is { } id && !string.Equals(c[matches[0]].TrimEnd('+'), id, StringComparison.Ordinal))
        {
            return false;
        }
        pick["index"] = matches[0];
        return true;
    }

    /// <summary>The ref of the earliest native save anchor of the bundle (any save of a run holds the run's unlock state).</summary>
    public static string? FirstSaveRef(JsonObject bundle)
    {
        if (bundle["anchors"] is not JsonArray anchors)
        {
            return null;
        }
        return anchors.OfType<JsonObject>()
            .Where(a => a["ref"]?.GetValue<string>() is { } r && r.EndsWith(".save", StringComparison.Ordinal))
            .OrderBy(a => a["seq"]?.GetValue<int>() ?? int.MaxValue)
            .Select(a => a["ref"]!.GetValue<string>())
            .FirstOrDefault();
    }

    /// <summary>
    /// recorder_gap (recorder 0.4.0, merchant hooks degraded on v0.113.0: 1794627260-62HT28MSUWTR floors 14 and 36): a shop room
    /// carries no shop_buy / shop_remove decision, only the removal's card select, while the floor summary lists what was
    /// bought (bought_relics, bought_potions, cards_gained) and removed (cards_removed). The purchases are inserted as decisions
    /// without a pre_state (replayed, not compared): a removal right before its card select, an item before the first
    /// decision when that decision's pre_state already shows it (relic / potion owned, card among the select candidates),
    /// otherwise after the room's last decision. Prices are left out (the sim prices are checked by the gold at the next
    /// observed state). Returns the number of inserted decisions.
    /// </summary>
    public static int SynthesizeShopPurchases(JsonObject segment)
    {
        if (segment["kind"]?.GetValue<string>() != SegmentKinds.Room || segment["room_type"]?.GetValue<string>() != "Shop"
            || segment["decisions"] is not JsonArray decisions
            || decisions.Any(d => d?["action"]?["type"]?.GetValue<string>() is V2Action.ShopBuy or V2Action.ShopRemove or V2Action.ShopLeave)
            || segment["floor_summary"]?["player_stats"] is not JsonObject stats)
        {
            return 0;
        }
        static string Strip(string id) => id.Contains('.') ? id[(id.IndexOf('.') + 1)..] : id;
        static List<string> Ids(JsonNode? n, string? field) => (n as JsonArray ?? new JsonArray())
            .Select(x => field == null ? x?.GetValue<string>() : x?[field]?.GetValue<string>()).Where(x => x != null).Select(x => Strip(x!)).ToList();
        var items = new List<(string Category, string Id)>();
        items.AddRange(Ids(stats["bought_relics"], null).Select(id => ("relic", id)));
        items.AddRange(Ids(stats["bought_potions"], null).Select(id => ("potion", id)));
        items.AddRange(Ids(stats["cards_gained"], "id").Select(id => ("card", id)));
        int removals = Ids(stats["cards_removed"], "id").Count;
        if (items.Count == 0 && removals == 0)
        {
            return 0;
        }
        JsonObject Synth(string type, string? category, string? item) => new()
        {
            ["index"] = 0,
            ["screen"] = Screens.Shop,
            ["pre_state"] = null,
            ["oracle"] = new JsonObject { ["synthesized"] = "shop_summary" },
            ["action"] = type == V2Action.ShopRemove ? new JsonObject { ["type"] = type } : new JsonObject { ["type"] = type, ["category"] = category, ["item_id"] = item }
        };
        var first = decisions.Count > 0 ? decisions[0]?["pre_state"] : null;
        bool Visible((string Category, string Id) it) => it.Category switch
        {
            "relic" => (first?["player"]?["relics"] as JsonArray)?.Any(r => r?["id"]?.GetValue<string>() == it.Id) == true,
            "potion" => (first?["player"]?["potions"] as JsonArray)?.Any(r => r?["id"]?.GetValue<string>() == it.Id) == true,
            _ => (first?["select"]?["candidates"] as JsonArray)?.Any(r => r?["id"]?.GetValue<string>() == it.Id) == true
        };
        var before = items.Where(Visible).ToList();
        var after = items.Where(it => !Visible(it)).ToList();
        var list = decisions.Select(d => d!.DeepClone()).ToList();
        int inserted = 0;
        for (int i = 0; i < list.Count && removals > 0; i++)
        {
            if (list[i]?["action"] is JsonObject a && a["type"]?.GetValue<string>() == V2Action.Choose && a["context"]?.GetValue<string>() == "shop")
            {
                list.Insert(i, Synth(V2Action.ShopRemove, null, null));
                i++;
                removals--;
                inserted++;
            }
        }
        list.InsertRange(0, before.Select(it => (JsonNode)Synth(V2Action.ShopBuy, it.Category, it.Id)));
        int tail = list.Count;
        while (tail > 0 && list[tail - 1]?["action"]?["type"]?.GetValue<string>() is V2Action.MapMove or V2Action.NextAct)
        {
            tail--;
        }
        list.InsertRange(tail, after.Select(it => (JsonNode)Synth(V2Action.ShopBuy, it.Category, it.Id)));
        inserted += items.Count;
        decisions.Clear();
        for (int i = 0; i < list.Count; i++)
        {
            list[i]!["index"] = i;
            decisions.Add(list[i]);
        }
        return inserted;
    }

    private static string AttemptKey(JsonObject s)
    {
        return string.Join("|", s["act"]?.ToJsonString() ?? "-", s["floor"]?.ToJsonString() ?? "-", s["room_type"]?.ToJsonString() ?? "-", s["room_model_id"]?.ToJsonString() ?? "-");
    }

    public static G3RunResult RunFile(string path, bool resumeAtAnchors = false, bool everyAnchor = false, bool saveCheck = false)
    {
        var raw = JsonNode.Parse(File.ReadAllText(path))!.AsObject();
        var result = new G3RunResult
        {
            Lineage = raw["source"]?["lineage"]?.GetValue<string>() ?? Path.GetFileNameWithoutExtension(path),
            File = Path.GetFileName(path),
            GameVersion = raw["game_version"]?.GetValue<string>() ?? BundleRunner.UnknownVersion,
            Character = raw["character"]?.GetValue<string>() ?? string.Empty,
            Ascension = raw["ascension"]?.GetValue<int>() ?? 0,
            GameMode = raw["game_mode"]?.GetValue<string>() ?? "standard",
            RecordedResult = raw["outcome"]?["result"]?.GetValue<string>(),
            RecordedFloor = raw["outcome"]?["floor"]?.GetValue<int>(),
            Prepared = Prepare(raw, resumeAtAnchors),
            ResumeAtAnchors = resumeAtAnchors
        };
        RunBundle run;
        try
        {
            run = RunBundleJson.Parse(result.Prepared.Bundle.ToJsonString(), path);
        }
        catch (BundleFormatException ex)
        {
            result.Error = "bundle format: " + ex.Message;
            return result;
        }
        foreach (var s in run.Segments)
        {
            result.SegmentById[s.Id] = s;
        }
        using var rules = Sts2Sim.Core.Registry.GameVersions.Use(BundleRunner.RulesVersionFor(run.GameVersion));
        result.Segments.AddRange(G3Loop.Run(run, result.Counters, resumeAtAnchors, result.Prepared.ChainBreakAfter, everyAnchor, saveCheck ? result.SaveCheck : null));
        return result;
    }

    public static int RunMain(string[] args)
    {
        string? input = null;
        string? reportPath = null;
        string versions = "v0.111.0";
        bool verbose = false;
        bool anchors = false;
        bool everyAnchor = false;
        bool saveCheck = false;
        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            if (arg == "--anchors")
            {
                anchors = true;
            }
            else if (arg == "--save-check")
            {
                anchors = true;
                saveCheck = true;
            }
            else if (arg == "--anchors-every")
            {
                anchors = true;
                everyAnchor = true;
            }
            else if (arg is "--report" or "--versions")
            {
                if (i + 1 >= args.Length)
                {
                    Console.Error.WriteLine(Usage);
                    return 2;
                }
                if (arg == "--report") reportPath = args[++i];
                else versions = args[++i];
            }
            else if (arg is "-v" or "--verbose")
            {
                verbose = true;
            }
            else if (input == null && !arg.StartsWith('-'))
            {
                input = arg;
            }
            else
            {
                Console.Error.WriteLine($"unexpected argument '{arg}'");
                Console.Error.WriteLine(Usage);
                return 2;
            }
        }
        if (input == null)
        {
            Console.Error.WriteLine(Usage);
            return 2;
        }
        var wanted = versions == "all" ? null : new HashSet<string>(versions.Split(','), StringComparer.Ordinal);
        string? reportFull = reportPath != null ? Path.GetFullPath(reportPath) : null;
        var files = Program.DiscoverFiles(input, reportFull);
        var runs = new List<G3RunResult>();
        foreach (var f in files)
        {
            JsonNode? head;
            try
            {
                head = JsonNode.Parse(File.ReadAllText(f));
            }
            catch (JsonException)
            {
                continue;
            }
            if (head is not JsonObject o || o["bundle_version"]?.GetValue<int>() != 2 || o["kind"]?.GetValue<string>() != "run")
            {
                continue;
            }
            string version = o["game_version"]?.GetValue<string>() ?? BundleRunner.UnknownVersion;
            if (wanted != null && !wanted.Contains(version))
            {
                continue;
            }
            var r = RunFile(f, anchors, everyAnchor, saveCheck);
            runs.Add(r);
            Console.WriteLine(G3Report.Line(r));
            if (verbose && G3Report.FirstDivergence(r) is { } fd && fd.Divergence != null)
            {
                Console.WriteLine("    oracle: " + fd.Divergence.OracleProjection?.ToJsonString());
                Console.WriteLine("    sim:    " + fd.Divergence.SimProjection?.ToJsonString());
            }
        }
        var report = G3Report.Build(runs);
        Console.WriteLine(report["summary"]!.ToJsonString());
        if (reportFull != null)
        {
            File.WriteAllText(reportFull, report.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine("report: " + reportFull);
        }
        return 0;
    }
}

namespace Sts2Sim.Diff.V2;

public static class G3Report
{
    public static SegmentResult? FirstDivergence(G3RunResult r) => r.Segments.FirstOrDefault(s => s.Status != BundleStatus.Agree);

    public static int FloorsAgreed(G3RunResult r)
    {
        var fd = FirstDivergence(r);
        if (fd == null)
        {
            var last = r.Segments.Count > 0 && r.SegmentById.TryGetValue(r.Segments[^1].SegmentId, out var ls) ? ls.Floor ?? 0 : 0;
            return last;
        }
        return r.SegmentById.TryGetValue(fd.SegmentId, out var seg) ? Math.Max(0, (seg.Floor ?? 1) - 1) : 0;
    }

    public static bool ReachedEnd(G3RunResult r) => r.Error == null && r.Prepared?.TruncatedAt == null && FirstDivergence(r) == null && r.Segments.Count > 0;

    private static JsonObject SoftDiffSummary(G3RunResult r)
    {
        var counts = new SortedDictionary<string, int>(StringComparer.Ordinal);
        foreach (var seg in r.Segments)
        {
            foreach (var soft in seg.SoftDiffs)
            {
                string path = System.Text.RegularExpressions.Regex.Replace(soft.Diff.Path, @"\[(\d+|combat_id=\d+)\]", "[]");
                string key = path + (soft.Diff.Note != null ? " | " + soft.Diff.Note : string.Empty);
                counts[key] = counts.TryGetValue(key, out int n) ? n + 1 : 1;
            }
        }
        var o = new JsonObject();
        foreach (var (k, v) in counts)
        {
            o[k] = v;
        }
        return o;
    }

    public static string Line(G3RunResult r)
    {
        if (r.Error != null)
        {
            return $"{r.Lineage}: ERROR {r.Error}";
        }
        var fd = FirstDivergence(r);
        int agreed = r.Segments.Count(s => s.Status == BundleStatus.Agree);
        string head = $"{r.Lineage} [{r.GameVersion} {r.Character} A{r.Ascension} {r.GameMode}]: {agreed}/{r.Segments.Count} segments agree, floors agreed {FloorsAgreed(r)}/{r.RecordedFloor}";
        if (fd == null)
        {
            return head + (r.Prepared?.TruncatedAt != null ? $", truncated at {r.Prepared.TruncatedAt} ({r.Prepared.TruncationReason})" : ", reached the recorded end");
        }
        var seg = r.SegmentById.GetValueOrDefault(fd.SegmentId);
        var first = fd.Divergence?.First;
        string where = seg != null ? $"{fd.SegmentId} {seg.Kind} f{seg.Floor} {seg.RoomType}/{seg.RoomModelId}" : fd.SegmentId;
        string detail = first != null ? $" field {first.Path}: oracle {first.Oracle?.ToJsonString() ?? "null"} sim {first.Sim?.ToJsonString() ?? "null"}{(first.Note != null ? " (" + first.Note + ")" : "")}" : "";
        return head + $"; first divergence {where} [{fd.Status} {fd.Class}] {fd.Reason}{detail}";
    }

    public static JsonObject Build(List<G3RunResult> runs)
    {
        var runArray = new JsonArray();
        var distribution = new JsonObject();
        var byClass = new SortedDictionary<string, int>(StringComparer.Ordinal);
        var areaRuns = new SortedDictionary<string, SortedSet<string>>(StringComparer.Ordinal);
        int reached = 0;
        int compared = 0;
        int agreedDecisions = 0;
        bool resume = runs.Any(r => r.ResumeAtAnchors);
        var resumeByClass = new SortedDictionary<string, int>(StringComparer.Ordinal);
        var resumeByStart = new SortedDictionary<string, int[]>(StringComparer.Ordinal);
        foreach (var r in runs)
        {
            var fd = FirstDivergence(r);
            int floors = FloorsAgreed(r);
            distribution[r.Lineage] = floors;
            if (ReachedEnd(r))
            {
                reached++;
            }
            string cls = r.Error != null ? DivergenceClass.ExporterBug : fd?.Class ?? (r.Prepared?.TruncatedAt != null ? "truncated" : "none");
            byClass[cls] = byClass.GetValueOrDefault(cls) + 1;
            var areas = CertifiedAreas(r);
            foreach (var a in areas)
            {
                if (!areaRuns.TryGetValue(a, out var set))
                {
                    areaRuns[a] = set = new SortedSet<string>(StringComparer.Ordinal);
                }
                set.Add(r.Lineage);
            }
            int c = r.Segments.Sum(s => s.DecisionsCompared);
            int ag = r.Segments.Sum(s => s.DecisionsAgreed);
            compared += c;
            agreedDecisions += ag;
            var o = new JsonObject
            {
                ["lineage"] = r.Lineage,
                ["file"] = r.File,
                ["game_version"] = r.GameVersion,
                ["character"] = r.Character,
                ["ascension"] = r.Ascension,
                ["game_mode"] = r.GameMode,
                ["recorded_result"] = r.RecordedResult,
                ["recorded_floor"] = r.RecordedFloor,
                ["segments_in_bundle"] = r.Prepared?.SegmentsInBundle,
                ["dropped_retry_attempts"] = r.Prepared?.DroppedAttempts.Count,
                // soft (tolerated) field differences, by path with the indices stripped, then the note
                ["soft_diffs"] = SoftDiffSummary(r),
                ["stale_pre_states"] = r.Counters.StalePreStates,
                ["auto_leaves"] = r.Counters.AutoLeaves,
                ["hoisted_decisions"] = r.Counters.Hoisted,
                ["resolved_hand_picks"] = r.Prepared?.ResolvedHandPicks,
                ["synthesized_shop_actions"] = r.Prepared?.SynthesizedShopActions,
                ["dropped_cancelled_rest_selects"] = r.Prepared?.DroppedCancelledRestSelects,
                ["reordered_hand_selects"] = r.Prepared?.ReorderedHandSelects,
                ["dropped_card_reward_skips"] = r.Counters.DroppedSkips,
                ["pick_order_fixes"] = r.Counters.PickOrderFixes,
                ["dropped_duplicate_proceeds"] = r.Counters.DroppedDuplicateProceeds,
                ["lagging_relic_lists"] = r.Counters.LaggingRelicLists,
                ["clicked_reward_snapshots"] = r.Counters.ClickedRewardSnapshots,
                ["dropped_architect_dialogue"] = r.Counters.DroppedArchitectDialogue,
                ["lagging_event_proceeds"] = r.Counters.LaggingEventProceeds,
                ["post_purchase_removal_snapshots"] = r.Counters.PostPurchaseRemovalSnapshots,
                ["truncated_at"] = r.Prepared?.TruncatedAt,
                ["truncation_reason"] = r.Prepared?.TruncationReason,
                ["error"] = r.Error,
                ["segments_replayed"] = r.Segments.Count(s => s.Status is BundleStatus.Agree or BundleStatus.HardDivergence or BundleStatus.SimException or BundleStatus.Error),
                ["segments_agreed"] = r.Segments.Count(s => s.Status == BundleStatus.Agree),
                ["decisions_compared"] = c,
                ["decisions_agreed"] = ag,
                ["decisions_unobserved"] = r.Segments.Sum(s => s.DecisionsUnobserved),
                ["floor_summaries_agreed"] = r.Segments.Count(s => s.FloorSummaryAgreed),
                ["combat_outcomes_agreed"] = r.Segments.Count(s => s.OutcomeAgreed),
                ["floors_agreed_before_first_divergence"] = floors,
                ["reached_recorded_end"] = ReachedEnd(r),
                ["certified_areas"] = new JsonArray(areas.Select(a => (JsonNode)a).ToArray()),
                ["first_divergence"] = fd != null ? Divergence(r, fd) : null,
                // Per replayed combat: which fights the replay reached and how many decisions each compared (Act-2 audit).
                ["combats"] = new JsonArray(r.Segments
                    .Where(s => s.SegmentKind == SegmentKinds.Combat && s.Status != BundleStatus.Skipped)
                    .Select(s => (JsonNode)new JsonObject
                    {
                        ["segment"] = s.SegmentId,
                        ["act"] = r.SegmentById.TryGetValue(s.SegmentId, out var bs) ? bs.Act : null,
                        ["floor"] = bs?.Floor,
                        ["room_model_id"] = bs?.RoomModelId,
                        ["status"] = s.Status.ToString(),
                        ["decisions_total"] = s.DecisionsTotal,
                        ["decisions_compared"] = s.DecisionsCompared,
                        ["decisions_agreed"] = s.DecisionsAgreed,
                        ["decisions_unobserved"] = s.DecisionsUnobserved,
                        ["outcome_agreed"] = s.OutcomeAgreed
                    }).ToArray())
            };
            if (resume)
            {
                // E3 --anchors: every replayed segment, its start (seed / chained / anchor:<kind>) and every divergence.
                var all = new JsonArray();
                foreach (var s in r.Segments.Where(x => x.Status is not BundleStatus.Agree and not BundleStatus.Skipped))
                {
                    all.Add(Divergence(r, s));
                    string k = s.Class ?? s.Status.ToString();
                    resumeByClass[k] = resumeByClass.GetValueOrDefault(k) + 1;
                }
                foreach (var s in r.Segments.Where(x => x.Status != BundleStatus.Skipped))
                {
                    string start = s.StartMode ?? "?";
                    if (!resumeByStart.TryGetValue(start, out var row))
                    {
                        resumeByStart[start] = row = new int[4];
                    }
                    row[0]++;
                    row[1] += s.Status == BundleStatus.Agree ? 1 : 0;
                    row[2] += s.DecisionsCompared;
                    row[3] += s.DecisionsAgreed;
                }
                o["segments_from_anchor"] = r.Segments.Count(s => s.StartMode?.StartsWith("anchor:", StringComparison.Ordinal) == true);
                o["truncated_segments"] = new JsonArray((r.Prepared?.TruncatedSegments ?? new List<string>()).Select(x => (JsonNode)x).ToArray());
                o["segment_results"] = new JsonArray(r.Segments.Select(s => (JsonNode)new JsonObject
                {
                    ["segment"] = s.SegmentId,
                    ["status"] = s.Status.ToString(),
                    ["start"] = s.StartMode,
                    ["compared"] = s.DecisionsCompared,
                    ["agreed"] = s.DecisionsAgreed
                }).ToArray());
                o["divergences"] = all;
                if (r.SaveCheck.Count > 0)
                {
                    o["save_check"] = new JsonObject
                    {
                        ["checked"] = r.SaveCheck.Count,
                        ["equal"] = r.SaveCheck.Count(x => x.Diff.Count == 0),
                        ["differing"] = new JsonArray(r.SaveCheck.Where(x => x.Diff.Count > 0).Select(x => (JsonNode)new JsonObject
                        {
                            ["segment"] = x.Segment,
                            ["lines"] = new JsonArray(x.Diff.Take(40).Select(l => (JsonNode)l).ToArray())
                        }).ToArray())
                    };
                }
            }
            runArray.Add(o);
        }
        var areaObj = new JsonObject();
        foreach (var (area, set) in areaRuns)
        {
            areaObj[area] = new JsonArray(set.Select(x => (JsonNode)x).ToArray());
        }
        var classObj = new JsonObject();
        foreach (var (k, v) in byClass)
        {
            classObj[k] = v;
        }
        var floorsList = runs.Select(FloorsAgreed).OrderBy(x => x).ToList();
        JsonObject? resumeObj = null;
        if (resume)
        {
            var byStart = new JsonObject();
            foreach (var (k, row) in resumeByStart)
            {
                byStart[k] = new JsonObject { ["segments"] = row[0], ["agreed"] = row[1], ["decisions_compared"] = row[2], ["decisions_agreed"] = row[3] };
            }
            var cls = new JsonObject();
            foreach (var (k, v) in resumeByClass)
            {
                cls[k] = v;
            }
            resumeObj = new JsonObject
            {
                ["segments_replayed"] = runs.Sum(r => r.Segments.Count(s => s.Status != BundleStatus.Skipped)),
                ["segments_agreed"] = runs.Sum(r => r.Segments.Count(s => s.Status == BundleStatus.Agree)),
                ["segments_skipped"] = runs.Sum(r => r.Segments.Count(s => s.Status == BundleStatus.Skipped)),
                ["by_start"] = byStart,
                ["divergences_by_class"] = cls
            };
        }
        return new JsonObject
        {
            ["report"] = "g3-run-replay",
            ["report_version"] = 1,
            ["summary"] = new JsonObject
            {
                ["runs"] = runs.Count,
                ["runs_reaching_recorded_end"] = reached,
                ["decisions_compared"] = compared,
                ["decisions_agreed"] = agreedDecisions,
                ["floors_agreed_sorted"] = new JsonArray(floorsList.Select(x => (JsonNode)x).ToArray()),
                ["first_divergence_by_class"] = classObj,
                ["anchor_resume"] = resumeObj
            },
            ["floors_agreed_by_run"] = distribution,
            ["certified_areas"] = areaObj,
            ["runs"] = runArray
        };
    }

    private static JsonObject Divergence(G3RunResult r, SegmentResult fd)
    {
        var seg = r.SegmentById.GetValueOrDefault(fd.SegmentId);
        var d = fd.Divergence;
        int? index = d?.DecisionIndex ?? fd.ExceptionDecisionIndex;
        SegmentDecision? decision = seg != null && index is int i && i >= 0 && i < seg.Decisions.Count ? seg.Decisions[i] : null;
        return new JsonObject
        {
            ["segment"] = fd.SegmentId,
            ["segment_kind"] = fd.SegmentKind,
            ["act"] = seg?.Act,
            ["floor"] = seg?.Floor,
            ["room_type"] = seg?.RoomType,
            ["room_model_id"] = seg?.RoomModelId,
            ["status"] = fd.Status.ToString(),
            ["class"] = fd.Class,
            ["reason"] = fd.Reason,
            ["kind"] = d?.Kind,
            ["decision"] = index,
            ["screen"] = decision?.Screen,
            ["oracle_meta"] = decision?.Oracle?.DeepClone(),
            ["field"] = d?.First.Path,
            ["oracle_value"] = d?.First.Oracle?.DeepClone(),
            ["sim_value"] = d?.First.Sim?.DeepClone(),
            ["note"] = d?.First.Note,
            ["all_hard"] = d != null ? new JsonArray(d.AllHard.Take(12).Select(x => (JsonNode)new JsonObject
            {
                ["path"] = x.Path,
                ["oracle"] = x.Oracle?.DeepClone(),
                ["sim"] = x.Sim?.DeepClone(),
                ["note"] = x.Note
            }).ToArray()) : null,
            ["action"] = d?.Action?.DeepClone() ?? decision?.Action.ToJson(),
            ["exporter_reasons"] = seg != null ? new JsonArray(seg.EligibilityReasons.Select(x => (JsonNode)x).ToArray()) : null,
            ["oracle_projection"] = d?.OracleProjection?.DeepClone(),
            ["sim_projection"] = d?.SimProjection?.DeepClone(),
            ["exception"] = fd.ExceptionDetail is { } ex ? ex[..Math.Min(ex.Length, 1500)] : null
        };
    }

    public static List<string> CertifiedAreas(G3RunResult r)
    {
        var areas = new SortedSet<string>(StringComparer.Ordinal);
        foreach (var s in r.Segments.Where(x => x.Status == BundleStatus.Agree))
        {
            if (!r.SegmentById.TryGetValue(s.SegmentId, out var seg))
            {
                continue;
            }
            if (seg.FloorSummary != null && s.FloorSummaryAgreed)
            {
                areas.Add("floor_summary");
            }
            if (seg.Kind == SegmentKinds.Combat)
            {
                if (s.OutcomeAgreed)
                {
                    areas.Add("combat");
                }
                continue;
            }
            if (seg.RoomModelId is { } mid)
            {
                string id = RunScreenProjector.StripCategory(mid);
                if (id == "NEOW")
                {
                    areas.Add("neow");
                }
                else if (seg.RoomType == "Event" && seg.Kind == SegmentKinds.Room)
                {
                    areas.Add("event:" + id);
                }
            }
            foreach (int i in s.AgreedIndices)
            {
                var d = seg.Decisions[i];
                areas.Add(d.Screen switch
                {
                    Screens.Map when d.PreState?["map"]?["nodes"] != null => "map_generation",
                    Screens.Map => "map_travel",
                    Screens.Rewards => "rewards",
                    Screens.CardReward => "card_reward",
                    Screens.Shop => "shop",
                    Screens.RestSite => "rest_site",
                    Screens.Treasure => "treasure",
                    Screens.Event => "event_screen",
                    Screens.Select => "deck_select",
                    _ => d.Screen
                });
                if (d.Action.Type == V2Action.NextAct)
                {
                    areas.Add("act_transition");
                }
                if (d.RoomEntered != null)
                {
                    areas.Add("room_roll");
                }
            }
        }
        return areas.ToList();
    }
}

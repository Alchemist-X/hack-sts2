using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using HarmonyLib;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Context;
using MegaCrit.Sts2.Core.Entities.FoolArrows;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Hooks;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Powers;
using MegaCrit.Sts2.Core.Rooms;
using Sts2Recorder.Core;

namespace Sts2Recorder.Game;

/// <summary>
/// Recorder 0.4.2: per-arrow events for the Fool (game v0.113.0), all for the LOCAL player's
/// arrows only. Observation only: prefixes on the game's own hook dispatchers read their
/// arguments and return; status / slot changes are read through the same C# events the arrow
/// UI listens to (NFoolArrowUi / NFoolCombatUi). Nothing is changed, awaited or delayed.
///
///   arrow_shot       combat-history ArrowShotEntry (EventTap), now with `slot`
///   arrow_impaled    prefix on Hook.AfterArrowImpaled   (ArrowCmd.ImpaleTarget, after AddArrow)
///   arrow_dislodged  prefix on Hook.AfterArrowDislodged (ArrowCmd.DislodgeArrow, before RetrieveArrow)
///   arrow_retrieved  ArrowSlot.ArrowStatusUpdated, Away -> Retrieved
///   arrow_destroyed  ArrowSlot.ArrowStatusUpdated, -> Destroyed
///   arrow_slot_gained PlayerCombatState.ArrowsChanged (a slot added during combat: QUIVER, a Shoot
///                    card entering a non-Fool character's pile); the combat's base slots are in
///                    the first combat snapshot instead.
/// Subscriptions are made at CombatSetUp (PlayerCombatState is rebuilt per combat, so are its
/// slots) and dropped at CombatEnded and at the next CombatSetUp.
/// </summary>
public static class FoolTap
{
    internal sealed record HookTarget(Type Type, string Method, string Prefix);

    // Pure metadata for scripts/RecorderContractCheck (resolved against sts2.dll by reflection).
    internal static IReadOnlyList<HookTarget> GetPatchPlan() => new[]
    {
        new HookTarget(typeof(Hook), "AfterArrowImpaled", nameof(AfterArrowImpaledPrefix)),
        new HookTarget(typeof(Hook), "AfterArrowDislodged", nameof(AfterArrowDislodgedPrefix)),
    };

    private sealed class SlotWatch
    {
        public int Index;
        public ArrowStatus Last;
        public Action? Handler;
    }

    private static bool _staticSubscribed;
    private static readonly Dictionary<ArrowSlot, SlotWatch> _slots = new(ReferenceEqualityComparer.Instance);
    private static PlayerCombatState? _watchedState;
    private static Action? _arrowsChangedHandler;

    internal static void ApplyPatches(Harmony harmony)
    {
        RecorderMod.TryPatch(harmony, "patch:Hook.AfterArrowImpaled",
            () => AccessTools.Method(typeof(Hook), "AfterArrowImpaled"),
            prefix: new HarmonyMethod(typeof(FoolTap), nameof(AfterArrowImpaledPrefix)));
        RecorderMod.TryPatch(harmony, "patch:Hook.AfterArrowDislodged",
            () => AccessTools.Method(typeof(Hook), "AfterArrowDislodged"),
            prefix: new HarmonyMethod(typeof(FoolTap), nameof(AfterArrowDislodgedPrefix)));
    }

    internal static void SubscribeStaticEvents()
    {
        if (_staticSubscribed) return;
        _staticSubscribed = true;
        RecorderMod.TrySubscribe("event:CombatManager.CombatSetUp(FoolTap)",
            () => CombatManager.Instance.CombatSetUp += OnCombatSetUp);
        RecorderMod.TrySubscribe("event:CombatManager.CombatEnded(FoolTap)",
            () => CombatManager.Instance.CombatEnded += OnCombatEnded);
    }

    // ---- Hook.* prefixes (Harmony binds by parameter name) -------------------------------

    private static void AfterArrowImpaledPrefix(ImpaledPower power, ArrowSlot arrow, CardModel? source)
    {
        RecordHostEvent("arrow_impaled", power, arrow, source);
    }

    private static void AfterArrowDislodgedPrefix(ImpaledPower power, ArrowSlot arrow, CardModel? source)
    {
        RecordHostEvent("arrow_dislodged", power, arrow, source);
    }

    private static void RecordHostEvent(string entry, ImpaledPower power, ArrowSlot arrow, CardModel? source)
    {
        try
        {
            var session = RecorderMod.Session;
            if (session == null || arrow == null || !LocalContext.IsMe(arrow.owner)) return;
            var host = power?.Owner;
            var data = new JsonObject
            {
                ["slot"] = SlotIndex(arrow),
                ["target_combat_id"] = host?.CombatId is uint id ? (long)id : null,
                ["target"] = JsonDescribe.Creature(host),
                // After AddArrow (impaled) / after RemoveFirstArrow (dislodged): what the enemy now holds.
                ["arrows_in_target"] = JsonDescribe.Try<int?>(() => power!.Arrows.Count),
                ["hit_counter"] = JsonDescribe.Try<int?>(() => power!.HitCounter),
                ["card_source"] = JsonDescribe.Card(source),
            };
            session.RecordEvent(entry, data);
        }
        catch (Exception ex)
        {
            RecorderMod.Report("FoolTap." + entry, ex);
        }
    }

    // ---- per-combat subscriptions ---------------------------------------------------------

    private static void OnCombatSetUp(CombatState state)
    {
        try
        {
            Detach();
            var me = LocalContext.GetMe(state);
            var pcs = me?.PlayerCombatState;
            if (pcs == null) return;
            _watchedState = pcs;
            _arrowsChangedHandler = OnArrowsChanged;
            try
            {
                pcs.ArrowsChanged += _arrowsChangedHandler;
            }
            catch (Exception ex)
            {
                RecorderMod.Session?.AddDegradedHook("event:PlayerCombatState.ArrowsChanged");
                RecorderMod.Report("FoolTap.OnCombatSetUp", ex);
            }
            var arrows = pcs.Arrows;
            for (int i = 0; i < arrows.Count; i++)
                Watch(arrows[i], i);
        }
        catch (Exception ex)
        {
            RecorderMod.Report("FoolTap.OnCombatSetUp", ex);
        }
    }

    private static void OnCombatEnded(CombatRoom room)
    {
        try
        {
            Detach();
        }
        catch (Exception ex)
        {
            RecorderMod.Report("FoolTap.OnCombatEnded", ex);
        }
    }

    private static void Detach()
    {
        foreach (var (slot, watch) in _slots)
        {
            try
            {
                if (watch.Handler != null) slot.ArrowStatusUpdated -= watch.Handler;
            }
            catch
            {
                // Slot already gone with its combat.
            }
        }
        _slots.Clear();
        if (_watchedState != null && _arrowsChangedHandler != null)
        {
            try
            {
                _watchedState.ArrowsChanged -= _arrowsChangedHandler;
            }
            catch
            {
                // PlayerCombatState torn down.
            }
        }
        _watchedState = null;
        _arrowsChangedHandler = null;
    }

    private static void Watch(ArrowSlot slot, int index)
    {
        if (_slots.ContainsKey(slot)) return;
        var watch = new SlotWatch { Index = index, Last = slot.Status };
        watch.Handler = () => OnStatusUpdated(slot);
        try
        {
            slot.ArrowStatusUpdated += watch.Handler;
            _slots[slot] = watch;
        }
        catch (Exception ex)
        {
            RecorderMod.Session?.AddDegradedHook("event:ArrowSlot.ArrowStatusUpdated");
            RecorderMod.Report("FoolTap.Watch", ex);
        }
    }

    private static void OnArrowsChanged()
    {
        try
        {
            var pcs = _watchedState;
            if (pcs == null) return;
            var arrows = pcs.Arrows;
            for (int i = 0; i < arrows.Count; i++)
            {
                if (_slots.ContainsKey(arrows[i])) continue;
                Watch(arrows[i], i);
                RecorderMod.Session?.RecordEvent("arrow_slot_gained", new JsonObject
                {
                    ["slot"] = i,
                    ["slots"] = arrows.Count,
                    ["status"] = arrows[i].Status.ToString(),
                });
            }
        }
        catch (Exception ex)
        {
            RecorderMod.Report("FoolTap.OnArrowsChanged", ex);
        }
    }

    private static void OnStatusUpdated(ArrowSlot slot)
    {
        try
        {
            if (!_slots.TryGetValue(slot, out var watch)) return;
            var from = watch.Last;
            var to = slot.Status;
            watch.Last = to;
            var entry = FoolStateJson.TransitionEntry(from.ToString(), to.ToString());
            if (entry == null) return;
            RecorderMod.Session?.RecordEvent(entry, new JsonObject
            {
                ["slot"] = watch.Index,
                ["from"] = from.ToString(),
                ["to"] = to.ToString(),
            });
        }
        catch (Exception ex)
        {
            RecorderMod.Report("FoolTap.OnStatusUpdated", ex);
        }
    }

    /// <summary>Index of the slot in its owner's arrow list (the game's order), or -1.</summary>
    internal static int SlotIndex(ArrowSlot? slot)
    {
        if (slot == null) return -1;
        if (_slots.TryGetValue(slot, out var watch)) return watch.Index;
        var arrows = slot.owner?.PlayerCombatState?.Arrows;
        return arrows == null ? -1 : PassiveStateBuilder.IndexOfSlot(arrows, slot);
    }
}

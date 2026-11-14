using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;

namespace Sts2Recorder.Core;

/// <summary>
/// Game-agnostic JSON shapes for the Fool's visible combat state (recorder 0.4.2,
/// manifest schema_minor 1; docs/design.md "Fool state"). The game-side readers in
/// PassiveStateBuilder.Fool.cs / FoolTap.cs reduce the live objects to primitives and
/// call these builders, so the shapes are unit-tested without the game.
/// Status strings are the game's own ArrowStatus names.
/// </summary>
public static class FoolStateJson
{
    public const string Retrieved = "Retrieved";
    public const string Away = "Away";
    public const string Destroyed = "Destroyed";

    /// <summary>One arrow slot: its ArrowStatus name and, when Away, the combat id of the creature it sits in.</summary>
    public readonly record struct Slot(string Status, long? InCombatId);

    /// <summary>
    /// player.arrows = {slots, retrieved, away, destroyed, list:[{index, status, in_combat_id?}]}.
    /// `index` is the slot's position in the game's arrow list (shooting takes the LAST
    /// Retrieved slot). `in_combat_id` is present only for an Away arrow whose host was found.
    /// </summary>
    public static JsonObject BuildArrows(IReadOnlyList<Slot> slots)
    {
        int retrieved = 0, away = 0, destroyed = 0;
        var list = new JsonArray();
        for (int i = 0; i < slots.Count; i++)
        {
            var slot = slots[i];
            switch (slot.Status)
            {
                case Retrieved: retrieved++; break;
                case Away: away++; break;
                case Destroyed: destroyed++; break;
            }
            var row = new JsonObject
            {
                ["index"] = i,
                ["status"] = slot.Status,
            };
            if (slot.Status == Away && slot.InCombatId is long host)
            {
                row["in_combat_id"] = host;
            }
            list.Add(row);
        }
        return new JsonObject
        {
            ["slots"] = slots.Count,
            ["retrieved"] = retrieved,
            ["away"] = away,
            ["destroyed"] = destroyed,
            ["list"] = list,
        };
    }

    /// <summary>player.melody = {wah, cho, ki, count}: the three lit / unlit symbols; count = lit symbols.</summary>
    public static JsonObject BuildMelody(bool wah, bool cho, bool ki)
    {
        return new JsonObject
        {
            ["wah"] = wah,
            ["cho"] = cho,
            ["ki"] = ki,
            ["count"] = (wah ? 1 : 0) + (cho ? 1 : 0) + (ki ? 1 : 0),
        };
    }

    /// <summary>
    /// enemy.impaled = {arrows, slots, hit_counter}: the local player's arrows in this enemy
    /// (slot indexes in impale order, first = next to be dislodged) and IMPALED_POWER's
    /// HitCounter (the number its icon shows).
    /// </summary>
    public static JsonObject BuildImpaled(IReadOnlyList<int> slotIndexes, int hitCounter)
    {
        var slots = new JsonArray();
        foreach (var index in slotIndexes)
        {
            slots.Add(index);
        }
        return new JsonObject
        {
            ["arrows"] = slotIndexes.Count,
            ["slots"] = slots,
            ["hit_counter"] = hitCounter,
        };
    }

    /// <summary>
    /// events.jsonl entry name for an arrow status transition, or null when the transition
    /// is not recorded here. Retrieved -> Away (a shot) is already the combat-history
    /// `arrow_shot` entry, so it is not duplicated.
    /// </summary>
    public static string? TransitionEntry(string from, string to)
    {
        if (string.Equals(from, to, StringComparison.Ordinal))
        {
            return null;
        }
        if (to == Destroyed)
        {
            return "arrow_destroyed";
        }
        if (to == Retrieved && from == Away)
        {
            return "arrow_retrieved";
        }
        return null;
    }

    /// <summary>Card tags in enum order without None, e.g. ["Strike"] or ["Shoot", "Ki"].</summary>
    public static JsonArray Tags(IEnumerable<(int Value, string Name)> tags)
    {
        var sorted = new List<(int Value, string Name)>(tags);
        sorted.Sort((a, b) => a.Value.CompareTo(b.Value));
        var array = new JsonArray();
        var seen = new HashSet<int>();
        foreach (var (value, name) in sorted)
        {
            if (value == 0 || !seen.Add(value))
            {
                continue; // CardTag.None
            }
            array.Add(name);
        }
        return array;
    }
}

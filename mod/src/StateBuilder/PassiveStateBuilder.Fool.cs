// Sts2Recorder 0.4.2 (game v0.113.0): the Fool's visible combat state.
// What the player sees (docs/hook-map.md, "Fool state addendum"):
//   - NFoolCombatUi (Nodes.Combat/NFoolCombatUi.cs): one icon per arrow slot, white when
//     Retrieved, faded when Away, hidden when Destroyed (NFoolArrowUi.cs), and the Wah / Cho /
//     Ki symbols lit while MelodyCmd.PlayedThisTurn is true. The bar is shown for the Fool, or
//     for any character with at least one arrow slot or one lit symbol (RefreshVisibility).
//   - On each enemy: the IMPALED_POWER icon (DisplayAmount = HitCounter) and one arrow sprite
//     per impaled arrow (NImpaledArrowVfx).
// The recorder emits player.arrows / player.melody / enemy.impaled / card tags only when that
// bar would be visible, so recordings of every other character are byte-identical to 0.4.1.
// Read-only: fields and the game's own pure queries (MelodyCmd.PlayedThisTurn); no RNG, no
// draw order, no hidden per-arrow flags (DestroyAfterImpaled is not drawn and not recorded).

using System;
using System.Collections.Generic;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.FoolArrows;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Characters;
using MegaCrit.Sts2.Core.Models.Powers;
using Sts2Recorder.Core;

namespace Sts2Recorder.Game;

public static partial class PassiveStateBuilder
{
    /// <summary>What the Fool combat bar shows for one player, read once per snapshot.</summary>
    private sealed class FoolView
    {
        public required IReadOnlyList<ArrowSlot> Arrows { get; init; }
        public required bool Wah { get; init; }
        public required bool Cho { get; init; }
        public required bool Ki { get; init; }
    }

    /// <summary>
    /// Null when the Fool bar is hidden for this player (NFoolCombatUi.RefreshVisibility:
    /// not the Fool, no arrow slot, no lit melody symbol). Never throws.
    /// </summary>
    private static FoolView? ReadFoolView(Player player, PlayerCombatState combatState)
    {
        try
        {
            var arrows = combatState.Arrows; // a copy (ToList) of the game's ordered list
            bool wah = MelodyCmd.PlayedThisTurn(player, CardTag.Wah);
            bool cho = MelodyCmd.PlayedThisTurn(player, CardTag.Cho);
            bool ki = MelodyCmd.PlayedThisTurn(player, CardTag.Ki);
            if (!(player.Character is Fool) && arrows.Count == 0 && !wah && !cho && !ki)
            {
                return null;
            }
            return new FoolView { Arrows = arrows, Wah = wah, Cho = cho, Ki = ki };
        }
        catch
        {
            return null;
        }
    }

    /// <summary>player.arrows: per slot its ArrowStatus and, when Away, the host creature's combat id.</summary>
    private static object BuildArrowsState(Player player, FoolView view)
    {
        try
        {
            var hosts = ArrowHosts(player);
            var slots = new List<FoolStateJson.Slot>(view.Arrows.Count);
            foreach (var arrow in view.Arrows)
            {
                long? host = hosts.TryGetValue(arrow, out var id) ? id : null;
                slots.Add(new FoolStateJson.Slot(arrow.Status.ToString(), host));
            }
            return FoolStateJson.BuildArrows(slots);
        }
        catch (Exception ex)
        {
            return SectionError(ex);
        }
    }

    private static object BuildMelodyState(FoolView view) =>
        FoolStateJson.BuildMelody(view.Wah, view.Cho, view.Ki);

    /// <summary>ArrowSlot -> combat id of the creature whose IMPALED_POWER (applied by this player) holds it.</summary>
    private static Dictionary<ArrowSlot, long> ArrowHosts(Player player)
    {
        var hosts = new Dictionary<ArrowSlot, long>(ReferenceEqualityComparer.Instance);
        var combat = player.Creature.CombatState;
        if (combat == null) return hosts;
        foreach (var creature in combat.Enemies)
        {
            var power = PlayersImpaledPower(creature, player);
            if (power == null || creature.CombatId is not uint id) continue;
            foreach (var arrow in power.Arrows)
                hosts[arrow] = id;
        }
        return hosts;
    }

    private static ImpaledPower? PlayersImpaledPower(Creature creature, Player player)
    {
        foreach (var power in creature.GetPowerInstances<ImpaledPower>())
        {
            if (power.Applier == player.Creature)
                return power;
        }
        return null;
    }

    /// <summary>
    /// enemy.impaled for the local player's IMPALED_POWER on this enemy, or null when it has none.
    /// `slots` are indexes into player.arrows.list, in the power's order (first = next dislodged).
    /// </summary>
    private static object? BuildImpaledState(Creature enemy, Player? me, IReadOnlyList<ArrowSlot>? myArrows)
    {
        if (me == null || myArrows == null || myArrows.Count == 0) return null;
        try
        {
            var power = PlayersImpaledPower(enemy, me);
            if (power == null) return null;
            var indexes = new List<int>();
            foreach (var arrow in power.Arrows)
                indexes.Add(IndexOfSlot(myArrows, arrow));
            return FoolStateJson.BuildImpaled(indexes, power.HitCounter);
        }
        catch (Exception ex)
        {
            return SectionError(ex);
        }
    }

    internal static int IndexOfSlot(IReadOnlyList<ArrowSlot> arrows, ArrowSlot? slot)
    {
        if (slot == null) return -1;
        for (int i = 0; i < arrows.Count; i++)
        {
            if (ReferenceEquals(arrows[i], slot))
                return i;
        }
        return -1;
    }

    /// <summary>Card tags (CardModel.Tags, enum order, None dropped), e.g. ["Shoot"]; null on failure.</summary>
    private static object? BuildCardTags(CardModel card)
    {
        try
        {
            var tags = new List<(int, string)>();
            foreach (var tag in card.Tags)
                tags.Add(((int)tag, tag.ToString()));
            return FoolStateJson.Tags(tags);
        }
        catch
        {
            return null;
        }
    }
}

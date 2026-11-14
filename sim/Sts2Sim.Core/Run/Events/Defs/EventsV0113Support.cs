namespace Sts2Sim.Core.Run;

/// <summary>
/// Helpers for the five events new in v0.113.0 (MuseumOfTorture, ShrineOfTheWarlord, ThermaeNonupeipe,
/// WaterfallOfObviousSecrets, WuppyInTrouble). Their relics and cards are ported by other batches; an id that is not
/// registered is skipped with an <see cref="FidelityFlag.ApproximatedRule"/> record, as <see cref="Events121Support"/> does.
/// </summary>
internal static class EventsV0113Support
{
    public const string NonCombatGenerationMissingSite = "Event v0.113.0: PlayerRngType.NonCombatGeneration not in this build; event Rng used instead";

    public const string RelicPropertyMissingSite = "Event v0.113.0: relic has no settable property; value not applied";

    /// <summary>Creates the relic, lets <paramref name="configure"/> set it up, then obtains it (null when unported).</summary>
    public static RelicModel? ObtainRelic(RunState rs, string relicId, PlayerState player, Action<RelicModel>? configure = null)
    {
        if (!RelicRegistry.Models.Contains(relicId))
        {
            rs.Fidelity.Record(FidelityFlag.ApproximatedRule, Events121Support.UnportedRelicSite + " (" + relicId + ")");
            return null;
        }
        var relic = RelicRegistry.Create(relicId);
        configure?.Invoke(relic);
        return RelicCmd.Obtain(rs, relic, player);
    }

    /// <summary>
    /// The player's <c>PlayerRng.NonCombatGeneration</c> stream (PlayerRngType value added by v0.113.0, kernel batch). Looked
    /// up by name so this batch builds before the kernel lands; until then the event's own Rng is used and flagged.
    /// </summary>
    public static Rng NonCombatGeneration(RunState rs, PlayerState player, EventModel ev)
    {
        if (player.PlayerRng != null && Enum.TryParse("NonCombatGeneration", out PlayerRngType type))
        {
            return player.PlayerRng.Get(type);
        }
        rs.Fidelity.Record(FidelityFlag.ApproximatedRule, NonCombatGenerationMissingSite + " (" + ev.Id + ")");
        return EventKit3456.RngOf(ev);
    }

    /// <summary>Sets an int property the v0.113.0 relic exposes (Wuppy.MaxHp); flags when the ported relic lacks it.</summary>
    public static void SetIntProperty(RunState rs, RelicModel relic, string name, int value)
    {
        var property = relic.GetType().GetProperty(name, System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
        if (property == null || !property.CanWrite || property.PropertyType != typeof(int))
        {
            rs.Fidelity.Record(FidelityFlag.ApproximatedRule, RelicPropertyMissingSite + " (" + relic.Id + "." + name + ")");
            return;
        }
        property.SetValue(relic, value);
    }

    /// <summary>The current act's ancient id (null for a run without acts, e.g. a standalone test run).</summary>
    public static string? CurrentAncientId(RunState rs)
        => rs.CurrentActIndex >= 0 && rs.CurrentActIndex < rs.Acts.Count ? rs.Act.Rooms.AncientId : null;

    public static bool HasEventPet(PlayerState player)
    {
        // Models/Player.cs:669 (v0.113.0): any relic that AddsPet, or a Byrdonis Egg in the deck.
        var relics = player.Relics;
        for (int i = 0; i < relics.Count; i++)
        {
            if (relics[i].AddsPet)
            {
                return true;
            }
        }
        var deck = player.Deck;
        for (int i = 0; i < deck.Count; i++)
        {
            if (deck[i].Id == "BYRDONIS_EGG")
            {
                return true;
            }
        }
        return false;
    }
}

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool kernel K13). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Entities.Cards/TarotCards.cs:11-62
// (the 22 tarots in the game's order; the order matters: MYTHIC_FORM_POWER draws from this list with
// CombatCardSelection.NextItem, Models.Powers/MythicFormPower.cs:37) and Models/CardModel.cs:2866-2884 (IsAllowedInRun).
// A static list, not a model, so it carries no [VersionExclusive]; only v0.113.0 content (MYTHIC_FORM_POWER) reads it.
public static class TarotCards
{
    /// <summary>TarotCards.cs:16-60, in order.</summary>
    public static readonly IReadOnlyList<string> Ids = Array.AsReadOnly(new[]
    {
        "JUDGEMENT", "THE_FOOL", "THE_HIGH_PRIESTESS", "THE_EMPEROR", "THE_EMPRESS", "THE_HANGED_MAN", "THE_HIEROPHANT",
        "THE_CHARIOT", "JUSTICE", "THE_MAGICIAN", "THE_MOON", "THE_TOWER", "STRENGTH", "DEATH", "TEMPERANCE", "THE_DEVIL",
        "THE_HERMIT", "THE_LOVERS", "THE_STAR", "THE_SUN", "THE_WORLD", "WHEEL_OF_FORTUNE",
    });

    /// <summary>
    /// TarotCards.All: the 22 defs in order. Throws KeyNotFoundException while a tarot is not ported yet (batch C8 ports
    /// JUDGEMENT, THE_FOOL, THE_EMPRESS, THE_HANGED_MAN, THE_HIEROPHANT, STRENGTH, DEATH, THE_DEVIL, THE_HERMIT): a draw
    /// over a partial list would silently pick from the wrong list.
    /// </summary>
    public static IReadOnlyList<CardDef> All
    {
        get
        {
            var defs = new CardDef[Ids.Count];
            for (int i = 0; i < defs.Length; i++)
            {
                defs[i] = CardRegistry.Get(Ids[i]);
            }
            return defs;
        }
    }

    /// <summary>TarotCards.All.Where(c => c.IsAllowedInRun(rs)), in order (MythicFormPower.cs:37).</summary>
    public static List<CardDef> AllowedInRun(RunState rs)
    {
        ArgumentNullException.ThrowIfNull(rs);
        var all = All;
        var list = new List<CardDef>(all.Count);
        for (int i = 0; i < all.Count; i++)
        {
            if (IsAllowedInRun(all[i], rs))
            {
                list.Add(all[i]);
            }
        }
        return list;
    }

    /// <summary>
    /// CardModel.IsAllowedInRun (Models/CardModel.cs:2866-2884): with more than one player a SingleplayerOnly card is out,
    /// alone a MultiplayerOnly card is out. The Blitz game-mode check (:2879, IsAllowedInBlitz) is out of scope: the sim
    /// runs Standard only. Same rule as CardFactory.FilterForPlayerCount.
    /// </summary>
    public static bool IsAllowedInRun(CardDef card, RunState rs)
    {
        ArgumentNullException.ThrowIfNull(card);
        ArgumentNullException.ThrowIfNull(rs);
        if (rs.Players.Count > 1)
        {
            if (card.MultiplayerConstraint == CardMultiplayerConstraint.SingleplayerOnly)
            {
                return false;
            }
        }
        else if (card.MultiplayerConstraint == CardMultiplayerConstraint.MultiplayerOnly)
        {
            return false;
        }
        return true;
    }
}

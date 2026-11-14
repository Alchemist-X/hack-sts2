namespace Sts2Sim.Core.Combat.Pipeline;

// NEW in v0.113.0 (Fool kernel K9). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Commands/MelodyCmd.cs:100-148.
// The melody state (Wah / Cho / Ki played this turn, first play of a tag this turn) is derived entirely from the combat
// history, so it needs no new state: it clones and hashes with CombatHistory. A history entry's tags are its card def's
// CanonicalTags, looked up by HistoryCardPlay.CardId (the game reads e.CardPlay.Card.Tags, which is per model and
// constant: Models/CardModel.cs:2059). PlayMelodyVfx (MelodyCmd.cs:150-161) is VFX only and is not ported.
public static class MelodyCmd
{
    // MelodyCmd.cs:100-103
    public static bool PlayedWahThisTurn(CombatState cs, PlayerState player) => PlayedThisTurn(cs, player, CardTag.Wah);

    // MelodyCmd.cs:105-108
    public static bool PlayedChoThisTurn(CombatState cs, PlayerState player) => PlayedThisTurn(cs, player, CardTag.Cho);

    // MelodyCmd.cs:110-113
    public static bool PlayedKiThisTurn(CombatState cs, PlayerState player) => PlayedThisTurn(cs, player, CardTag.Ki);

    /// <summary>
    /// MelodyCmd.cs:115-123: true if a FINISHED card play this turn by <paramref name="player"/> had the tag. Autoplays and
    /// replays count (each is its own CardPlayFinished entry). Throws for a tag that is not Wah, Cho or Ki.
    /// </summary>
    public static bool PlayedThisTurn(CombatState cs, PlayerState player, CardTag cardTag)
    {
        ArgumentNullException.ThrowIfNull(cs);
        ArgumentNullException.ThrowIfNull(player);
        AssertSongTag(cardTag);
        var finished = cs.History.CardPlaysFinished;
        for (int i = 0; i < finished.Count; i++)
        {
            var e = finished[i];
            if (e.HappenedThisTurn(cs) && HasTag(e.CardPlay.CardId, cardTag) && e.CardPlay.PlayerId == player.CombatId)
            {
                return true;
            }
        }
        return false;
    }

    /// <summary>
    /// MelodyCmd.cs:125-133: <paramref name="play"/> is the first STARTED play this turn, by the same player, of a card
    /// with the tag. Each replay is its own CardPlay (CardModel.cs OnPlayWrapper builds one per play index), so a replay is
    /// never the first play. Comparison is by PlayId (the game compares CardPlay references). Throws for a non-song tag.
    /// </summary>
    public static bool IsFirstPlayThisTurn(CombatState cs, CardPlay play, CardTag cardTag)
    {
        ArgumentNullException.ThrowIfNull(cs);
        ArgumentNullException.ThrowIfNull(play);
        AssertSongTag(cardTag);
        var card = play.Card;
        int playerId = card.HasOwner ? card.Owner.CombatId : CombatHistory.NoId;
        var started = cs.History.CardPlaysStarted;
        for (int i = 0; i < started.Count; i++)
        {
            var e = started[i];
            if (e.HappenedThisTurn(cs) && HasTag(e.CardPlay.CardId, cardTag) && e.CardPlay.PlayerId == playerId)
            {
                // FirstOrDefault(...)?.CardPlay == cardPlay
                return e.CardPlay.IsSamePlay(play);
            }
        }
        return false;
    }

    /// <summary>
    /// The count of STARTED plays this turn by the owner of <paramref name="player"/> with the tag. Not a MelodyCmd method:
    /// MOTIF_POWER and LOST_LUTE_POWER test "== 1" on CardPlaysStarted themselves (plan 2.5); a shared helper for C6.
    /// </summary>
    public static int StartedPlaysThisTurn(CombatState cs, PlayerState player, CardTag cardTag)
    {
        ArgumentNullException.ThrowIfNull(cs);
        ArgumentNullException.ThrowIfNull(player);
        var started = cs.History.CardPlaysStarted;
        int n = 0;
        for (int i = 0; i < started.Count; i++)
        {
            var e = started[i];
            if (e.HappenedThisTurn(cs) && HasTag(e.CardPlay.CardId, cardTag) && e.CardPlay.PlayerId == player.CombatId)
            {
                n++;
            }
        }
        return n;
    }

    // MelodyCmd.cs:135-141: how many of Wah, Cho and Ki have been played this turn (0-3).
    public static int MelodiesThisTurn(CombatState cs, PlayerState player)
    {
        int num = 0;
        num += PlayedWahThisTurn(cs, player) ? 1 : 0;
        num += PlayedChoThisTurn(cs, player) ? 1 : 0;
        return num + (PlayedKiThisTurn(cs, player) ? 1 : 0);
    }

    // MelodyCmd.cs:143-146: finished plays this turn by the player of a card with any of Wah, Cho, Ki (no reader in the
    // game; ported for completeness).
    public static int MelodyCardsPlayedThisTurn(CombatState cs, PlayerState player)
    {
        ArgumentNullException.ThrowIfNull(cs);
        ArgumentNullException.ThrowIfNull(player);
        var finished = cs.History.CardPlaysFinished;
        int n = 0;
        for (int i = 0; i < finished.Count; i++)
        {
            var e = finished[i];
            if (e.HappenedThisTurn(cs) && IsMelodyCard(e.CardPlay.CardId) && e.CardPlay.PlayerId == player.CombatId)
            {
                n++;
            }
        }
        return n;
    }

    /// <summary>The card def has any of Wah, Cho, Ki among its canonical tags.</summary>
    public static bool IsMelodyCard(CardDef def)
    {
        ArgumentNullException.ThrowIfNull(def);
        var tags = def.CanonicalTags;
        return tags.Contains(CardTag.Wah) || tags.Contains(CardTag.Cho) || tags.Contains(CardTag.Ki);
    }

    public static bool IsSongTag(CardTag cardTag) => cardTag is CardTag.Wah or CardTag.Cho or CardTag.Ki;

    private static void AssertSongTag(CardTag cardTag)
    {
        if (!IsSongTag(cardTag))
        {
            throw new InvalidOperationException($"{cardTag} is not a valid song tag");
        }
    }

    private static bool IsMelodyCard(string cardId) => CardRegistry.TryGet(cardId, out var def) && IsMelodyCard(def);

    private static bool HasTag(string cardId, CardTag cardTag) => CardRegistry.TryGet(cardId, out var def) && def.CanonicalTags.Contains(cardTag);
}

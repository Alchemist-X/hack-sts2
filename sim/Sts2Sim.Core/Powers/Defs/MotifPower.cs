using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: MOTIF). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// MotifPower.cs (read through decompiled-d009478a Models.Powers/MotifPower.cs). Buff, Counter (:118-120).
// AfterCardPlayed (:57-78): for an own card, n = number of the card's melody tags (Wah, then Cho, then Ki) for which the count
// of STARTED plays this turn by the owner with that tag is exactly 1 (so this play is that tag's first; a replay is a second
// started play and never counts). If n > 0: draw n x Amount.
[VersionExclusive("0.113.0")]
public sealed class MotifPower : PowerModel
{
    public const string PowerId = "MOTIF_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        // :57 cardPlay.Card.Owner == Owner.Player
        if (Owner is not PlayerState player || !ReferenceEquals(CombatStatus.CardOwner(cs, cardPlay.Card), player))
        {
            return;
        }
        int n = FirstMelodyTagCount(cs, player, cardPlay.Card.Def);
        if (n > 0)
        {
            // :78 CardPileCmd.Draw(n * Amount, Owner.Player)
            CardPileCmd.Draw(cs, n * Amount, player);
        }
    }

    /// <summary>MotifPower.cs:59-73 (identical in LostLutePower.cs:59-73): for Wah, Cho, Ki on the card (the game reads
    /// cardPlay.Card.Tags; the sim's tags are CardDef.CanonicalTags), add 1 where StartedPlaysThisTurn == 1.</summary>
    public static int FirstMelodyTagCount(CombatState cs, PlayerState player, CardDef def)
    {
        var tags = def.CanonicalTags;
        int n = 0;
        if (tags.Contains(CardTag.Wah))
        {
            n += MelodyCmd.StartedPlaysThisTurn(cs, player, CardTag.Wah) == 1 ? 1 : 0;
        }
        if (tags.Contains(CardTag.Cho))
        {
            n += MelodyCmd.StartedPlaysThisTurn(cs, player, CardTag.Cho) == 1 ? 1 : 0;
        }
        if (tags.Contains(CardTag.Ki))
        {
            n += MelodyCmd.StartedPlaysThisTurn(cs, player, CardTag.Ki) == 1 ? 1 : 0;
        }
        return n;
    }
}

using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: LOST_LUTE). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// LostLutePower.cs (read through decompiled-d009478a Models.Powers/LostLutePower.cs; GAPS.md section 10). Buff, Counter
// (:111-113). AfterCardPlayed (:57-78): the same first-play-of-tag count as MOTIF_POWER (:59-73); if n > 0,
// CardPileCmd.AutoPlayFromDrawPile(Owner.Player, n x Amount, Top, forceExhaust: false) (:78).
[VersionExclusive("0.113.0")]
public sealed class LostLutePower : PowerModel
{
    public const string PowerId = "LOST_LUTE_POWER";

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
        int n = MotifPower.FirstMelodyTagCount(cs, player, cardPlay.Card.Def);
        if (n > 0)
        {
            CardPileCmd.AutoPlayFromDrawPile(cs, player, n * Amount, CardPilePosition.Top, forceExhaust: false);
        }
    }
}

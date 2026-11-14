using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: TUNE_POWER). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// FreeCardPower.cs (read through decompiled-d009478a Models.Powers/FreeCardPower.cs). Buff, Counter (:97-99). Like
// FREE_ATTACK_POWER / FREE_SKILL_POWER but for every card type: the owner's cards in the hand or the play pile cost 0 energy
// (TryModifyEnergyCostInCombatLate, :101-126), and every own card played from the hand or the play pile spends one stack
// (BeforeCardPlayed, :49-64: PowerCmd.Decrement). Star costs are not touched (the game class has no TryModifyStarCost).
[VersionExclusive("0.113.0")]
public sealed class FreeCardPower : PowerModel
{
    public const string PowerId = "FREE_CARD_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // FreeCardPower.cs:101-126
    public override bool TryModifyEnergyCostInCombatLate(CombatState cs, CardInstance card, decimal originalCost, out decimal modifiedCost)
    {
        modifiedCost = originalCost;
        if (!ReferenceEquals(CombatStatus.CardOwnerCreature(cs, card), Owner))
        {
            return false;
        }
        if (!IsInHandOrPlay(cs, card))
        {
            return false;
        }
        modifiedCost = 0m;
        return true;
    }

    // FreeCardPower.cs:49-64 (BeforeCardPlayed state machine)
    public override void BeforeCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        var card = cardPlay.Card;
        if (ReferenceEquals(CombatStatus.CardOwnerCreature(cs, card), Owner) && IsInHandOrPlay(cs, card))
        {
            PowerCmd.Decrement(cs, this);
        }
    }

    // :52-61 / :109-118: card.Pile?.Type is Hand or Play
    private static bool IsInHandOrPlay(CombatState cs, CardInstance card)
    {
        var pileType = card.GetPileType(cs);
        return pileType == PileType.Hand || pileType == PileType.Play;
    }
}

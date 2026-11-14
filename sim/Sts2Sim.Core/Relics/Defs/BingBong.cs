namespace Sts2Sim.Core.Relics;

public sealed class BingBong : RelicModel
{
    public const string RelicId = "BING_BONG";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    // v0.113.0: Models.Relics/BingBong.cs:52 drops the CardsToSkip set; the clone is added with clonedBy = this, which
    // already keeps it from being cloned again.
    public override void AfterCardChangedPiles(RunState rs, CardInstance card, PileType oldPileType, AbstractModel? clonedBy)
    {
        if (card.GetPileType(rs.Combat) != PileType.Deck || !card.HasOwner || !ReferenceEquals(card.Owner, Owner) || clonedBy != null)
        {
            return;
        }
        var clone = card.CloneForCombat(rs.AllocateCardInstanceId());
        clone.DeckVersionId = CardInstance.NoDeckVersion;
        CardPileCmd.Add(rs, clone, PileType.Deck, CardPilePosition.Bottom, this);
    }
}

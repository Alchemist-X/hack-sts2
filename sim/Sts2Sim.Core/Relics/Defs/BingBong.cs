namespace Sts2Sim.Core.Relics;

public sealed class BingBong : RelicModel
{
    public const string RelicId = "BING_BONG";

    // v0.111.0 Models.Relics/BingBong.cs:92-107 CardsToSkip (the clone it just added); dropped in v0.113.0. Kept for v0.111.0
    // runs: the set is read and written only under v0.111.0 rules and serialized only for them (06a2c25 canonical layout).
    private HashSet<int> _cardsToSkip = new();

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    // v0.113.0: Models.Relics/BingBong.cs:52 drops the CardsToSkip set; the clone is added with clonedBy = this, which
    // already keeps it from being cloned again.
    public override void AfterCardChangedPiles(RunState rs, CardInstance card, PileType oldPileType, AbstractModel? clonedBy)
    {
        if (!rs.IsV0113)
        {
            // v0.111.0 Models.Relics/BingBong.cs:53-57: ... && !CardsToSkip.Remove(card), then CardsToSkip.Add(clone)
            if (card.GetPileType(rs.Combat) != PileType.Deck || !card.HasOwner || !ReferenceEquals(card.Owner, Owner) || clonedBy != null || _cardsToSkip.Remove(card.InstanceId))
            {
                return;
            }
            var oldClone = card.CloneForCombat(rs.AllocateCardInstanceId());
            oldClone.DeckVersionId = CardInstance.NoDeckVersion;
            _cardsToSkip.Add(oldClone.InstanceId);
            CardPileCmd.Add(rs, oldClone, PileType.Deck, CardPilePosition.Bottom, this);
            return;
        }
        if (card.GetPileType(rs.Combat) != PileType.Deck || !card.HasOwner || !ReferenceEquals(card.Owner, Owner) || clonedBy != null)
        {
            return;
        }
        var clone = card.CloneForCombat(rs.AllocateCardInstanceId());
        clone.DeckVersionId = CardInstance.NoDeckVersion;
        CardPileCmd.Add(rs, clone, PileType.Deck, CardPilePosition.Bottom, this);
    }

    protected override void CopyMutableReferenceState(RelicModel source)
    {
        _cardsToSkip = new HashSet<int>(((BingBong)source)._cardsToSkip);
    }

    // v0.111.0 layout (06a2c25): the sorted CardsToSkip ids. A v0.113.0 BingBong writes no extra state.
    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        if (GameVersions.CurrentIsV0113)
        {
            return;
        }
        var ids = _cardsToSkip.ToList();
        ids.Sort();
        w.WriteInt32(ids.Count);
        foreach (var id in ids)
        {
            w.WriteInt32(id);
        }
    }
}

using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/EncorePower.cs (read
// through decompiled-d009478a Models.Powers/EncorePower.cs; GAPS.md section 10): Debuff (:100), Counter (:102). Internal data
// (:21-26): the cards whose play started while the power was on (cardsBeingPlayed) and the number of those plays that finished
// (numberOfCardsPlayedSinceApplied).
// - BeforeCardPlayed of an own card (:121-129): remember the card.
// - ShouldPlay (:131-139): an own card may be played only while played + beingPlayed.Count < Amount; other owners' cards always.
// - AfterCardPlayed of an own card (:141-155): only if the card was remembered, forget it (first match) and count one play.
// - AfterSideTurnEnd (:158-167, state machine :63-66): removed when its owner's side ends its turn.
// So ENCORE (whose own play started before the power existed) leaves exactly Amount more plays this turn.
// DisplayAmount (:104-106) = max(0, Amount - played); PlayerView has no mapping for it yet (integrator request).
//
// Sim state: the remembered cards are stored as card instance ids (a list: the game's List.Remove takes the first match), the
// count as an int; both are cloned (the list is copied) and hashed.
[VersionExclusive("0.113.0")]
public sealed class EncorePower : PowerModel
{
    public const string PowerId = "ENCORE_POWER";

    public const string PlaysRemainingKey = "PlaysRemaining";

    private List<int> _cardsBeingPlayed = new();

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Debuff;

    public override PowerStackType StackType => PowerStackType.Counter;

    /// <summary>numberOfCardsPlayedSinceApplied (EncorePower.cs:25).</summary>
    public int CardsPlayedSinceApplied { get; private set; }

    /// <summary>cardsBeingPlayed (EncorePower.cs:23), as card instance ids.</summary>
    public IReadOnlyList<int> CardsBeingPlayedIds => _cardsBeingPlayed;

    /// <summary>PlaysRemaining = Max(0, Amount - played) (EncorePower.cs:106); the game's DisplayAmount (:104).</summary>
    public int PlaysRemaining => Math.Max(0, Amount - CardsPlayedSinceApplied);

    private bool IsOwnCard(CombatState cs, CardInstance card) => ReferenceEquals(CombatStatus.CardOwnerCreature(cs, card), Owner);

    // EncorePower.cs:121-129
    public override void BeforeCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!IsOwnCard(cs, cardPlay.Card))
        {
            return;
        }
        _cardsBeingPlayed.Add(cardPlay.Card.InstanceId);
    }

    // EncorePower.cs:131-139
    public override bool ShouldPlay(CombatState cs, CardInstance card, AutoPlayType autoPlayType)
    {
        if (!IsOwnCard(cs, card))
        {
            return true;
        }
        return CardsPlayedSinceApplied + _cardsBeingPlayed.Count < Amount;
    }

    // EncorePower.cs:141-155
    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!IsOwnCard(cs, cardPlay.Card))
        {
            return;
        }
        if (!_cardsBeingPlayed.Remove(cardPlay.Card.InstanceId))
        {
            return;
        }
        CardsPlayedSinceApplied++;
    }

    // EncorePower.cs:158-167 (state machine :63-66)
    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (CombatStatus.ContainsById(participants, Owner))
        {
            PowerCmd.Remove(cs, this);
        }
    }

    protected override void CopyMutableReferenceState(PowerModel source)
    {
        _cardsBeingPlayed = new List<int>(((EncorePower)source)._cardsBeingPlayed);
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(CardsPlayedSinceApplied);
        w.WriteCount(_cardsBeingPlayed.Count);
        for (int i = 0; i < _cardsBeingPlayed.Count; i++)
        {
            w.WriteInt32(_cardsBeingPlayed[i]);
        }
    }
}

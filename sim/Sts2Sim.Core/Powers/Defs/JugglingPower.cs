namespace Sts2Sim.Core.Powers;

public sealed class JugglingPower : PowerModel
{
    public const string PowerId = "JUGGLING_POWER";

    public const int AttackThreshold = 3;

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public int AttacksPlayedThisTurn { get; private set; }

    // v0.113.0: Data.cardToClone (Models.Powers/JugglingPower.cs:24), held as the card's instance id so state clones stay
    // independent.
    public int? CardToCloneInstanceId { get; private set; }

    public override void AfterApplied(CombatState cs, CreatureState? applier, CardInstance? cardSource)
    {
        var owner = Owner;
        AttacksPlayedThisTurn = cs.History.CountOf<CardPlayStartedEntry>(e => e.CardPlay.CardType == CardType.Attack && owner is PlayerState p && e.CardPlay.PlayerId == p.CombatId && e.Stamp.HappenedThisTurn(cs));
    }

    public override void BeforeCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        var player = Owner as PlayerState;
        if (!ReferenceEquals(CombatStatus.CardOwner(cs, cardPlay.Card), player) || cardPlay.Card.Type != CardType.Attack)
        {
            return;
        }
        AttacksPlayedThisTurn++;
        // v0.113.0: Models.Powers/JugglingPower.cs:126-141 only marks the third attack; the clones are made after it was
        // played (AfterCardPlayed below), no longer before.
        if (AttacksPlayedThisTurn == AttackThreshold)
        {
            CardToCloneInstanceId = cardPlay.Card.InstanceId;
        }
    }

    // v0.113.0: Models.Powers/JugglingPower.cs:145 (state machine :64-90)
    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (CardToCloneInstanceId != cardPlay.Card.InstanceId)
        {
            return;
        }
        CardToCloneInstanceId = null;
        var player = Owner as PlayerState;
        for (int i = 0; i < Amount; i++)
        {
            var card = CreateClone(cs, cardPlay.Card);
            CardPileCmd.AddGeneratedCardToCombat(cs, card, PileType.Hand, player);
        }
    }

    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        AttacksPlayedThisTurn = 0;
    }

    private static CardInstance CreateClone(CombatState cs, CardInstance card)
    {
        if (card.GetCombatPile(cs) == null && card.IsInDeck)
        {
            throw new InvalidOperationException("Cannot create a clone of a card that is not in a combat pile.");
        }
        return card.CreateClone(cs);
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(AttacksPlayedThisTurn);
        w.WriteInt32(CardToCloneInstanceId ?? -1);
    }
}

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/ShowOffPower.cs (207 lines),
// read through decompiled-d009478a Models.Powers/ShowOffPower.cs (GAPS.md section 10). Buff, Counter (:163), Instanced (:165):
// every SHOW_OFF play makes its own instance.
// - ShowOffInstance: the SHOW_OFF card that applied it. The sim stores the card's InstanceId (and its deck-version id, so the
//   deck card is still reached if the combat card has left every combat pile; the game keeps the object reference).
// - AfterDeath (:181, state machine :54-60): a creature on the other side dies and every one of its powers says
//   ShouldOwnerDeathTriggerFatal -> ShowOffInstance?.IncreaseAim(Amount), then the power removes itself.
// - AfterSideTurnEnd (:195, state machine :125): removed at the end of its owner's side turn.
// Flash is UI.
[VersionExclusive("0.113.0")]
public sealed class ShowOffPower : PowerModel
{
    public const string PowerId = "SHOW_OFF_POWER";

    public const int NoCard = -1;

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

    public int ShowOffInstanceId { get; private set; } = NoCard;

    public int ShowOffDeckVersionId { get; private set; } = NoCard;

    public void SetShowOffInstance(CardInstance card)
    {
        ArgumentNullException.ThrowIfNull(card);
        ShowOffInstanceId = card.InstanceId;
        ShowOffDeckVersionId = card.DeckVersionId;
    }

    public override void AfterDeath(RunState rs, CreatureState creature, CardInstance? source, bool wasRemovalPrevented)
    {
        var cs = rs.Combat;
        if (cs == null || Owner == null)
        {
            return;
        }
        if (creature.Side == Owner.Side || !creature.Powers.All(p => p.ShouldOwnerDeathTriggerFatal(cs)))
        {
            return;
        }
        var card = FindShowOffInstance();
        if (card != null)
        {
            ShowOff.IncreaseAim(card, Amount);
        }
        PowerCmd.Remove(cs, this);
    }

    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        PowerCmd.Remove(cs, this);
    }

    /// <summary>The card the game's ShowOffInstance reference points at: the combat card if it is still in a combat pile, else the
    /// deck card it came from (the game's IncreaseAim would reach that deck card through DeckVersion).</summary>
    public CardInstance? FindShowOffInstance()
    {
        if (ShowOffInstanceId == NoCard || Owner is not PlayerState player)
        {
            return null;
        }
        var piles = player.AllPiles;
        for (int p = 0; p < piles.Count; p++)
        {
            var cards = piles[p].Cards;
            for (int i = 0; i < cards.Count; i++)
            {
                if (cards[i].InstanceId == ShowOffInstanceId)
                {
                    return cards[i];
                }
            }
        }
        var deck = player.Deck;
        for (int i = 0; i < deck.Count; i++)
        {
            if (deck[i].InstanceId == ShowOffInstanceId || (ShowOffDeckVersionId != NoCard && deck[i].InstanceId == ShowOffDeckVersionId))
            {
                return deck[i].Def is ShowOff ? deck[i] : null;
            }
        }
        return null;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(ShowOffInstanceId);
        w.WriteInt32(ShowOffDeckVersionId);
    }
}

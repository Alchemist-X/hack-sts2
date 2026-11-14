using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/StretchPower.cs. Source: EXERCISE_MAT (Fool pool). Like VIGOR for block: the owner's next
// block-gaining card play gets +Amount block on every powered block it grants, then the amount held when that play began is
// spent. Block from outside a card play (cardPlay == null, e.g. a card's own non-play effect) gets the bonus without spending.
[VersionExclusive("0.113.0")]
public sealed class StretchPower : PowerModel
{
    public const string PowerId = "STRETCH_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // Models.Powers/StretchPower.cs Data (cardPlay, amountWhenCardStarted, gaveBonusBlock)
    public CardPlay? PlayToModify { get; private set; }

    public int AmountWhenCardStarted { get; private set; }

    public bool GaveBonusBlock { get; private set; }

    // Models.Powers/StretchPower.cs:116-134
    public override void BeforeCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!ReferenceEquals(cardPlay.Card.Owner, Owner))
        {
            return;
        }
        if (!cardPlay.Card.GainsBlock)
        {
            return;
        }
        if (PlayToModify != null)
        {
            return;
        }
        PlayToModify = cardPlay;
        AmountWhenCardStarted = Amount;
    }

    // Models.Powers/StretchPower.cs:136-169
    public override decimal ModifyBlockAdditive(CombatState cs, CreatureState target, decimal block, ValueProp props, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (cardSource == null)
        {
            return 0m;
        }
        if (!ReferenceEquals(cardSource.Owner, Owner))
        {
            return 0m;
        }
        if (PlayToModify != null && !ReferenceEquals(PlayToModify, cardPlay))
        {
            return 0m;
        }
        if (!props.IsPoweredCardOrMonsterMoveBlock())
        {
            return 0m;
        }
        if (cardPlay == null)
        {
            return Amount;
        }
        if (PlayToModify == null)
        {
            return 0m;
        }
        if (!ReferenceEquals(PlayToModify.Card.Owner, cardSource.Owner))
        {
            return 0m;
        }
        GaveBonusBlock = true;
        return Amount;
    }

    // Models.Powers/StretchPower.cs:172 (state machine :64-79)
    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!ReferenceEquals(cardPlay, PlayToModify))
        {
            return;
        }
        PlayToModify = null;
        if (!GaveBonusBlock)
        {
            return;
        }
        GaveBonusBlock = false;
        PowerCmd.ModifyAmount(cs, this, -AmountWhenCardStarted, null, null);
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(PlayToModify != null);
        w.WriteInt32(AmountWhenCardStarted);
        w.WriteBool(GaveBonusBlock);
    }
}

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/QuietusPower.cs (274
// lines), read through decompiled-d009478a Models.Powers/QuietusPower.cs. Buff, Counter (:167-169).
// - AfterArrowShot (:176-191): when this power's owner shot a real arrow (arrow not null) from a source card (source not null),
//   the arrow is marked DestroyAfterImpaled: it is destroyed as soon as it impales (no dislodge hook, it never comes back).
// - BeforeAttack (:194-222): the first powered FromArrow attack by the owner (with a card or no model source) is remembered.
// - ModifyDamageMultiplicative (:225-245): x Amount on the owner's powered FromArrow damage, except damage from a card other
//   than the remembered command's source while a command is remembered (`cardSource != commandToModify.ModelSource`; a null
//   model source never equals a card).
// - AfterAttack (:248, body :64-66): after the remembered command, the power removes itself (so it multiplies one arrow
//   attack only).
// - AfterSideTurnEnd (:262, body :133-135): removed at the end of the turn of the side its owner belongs to.
//
// Sim representation (AimPower's pattern, KERNEL.md section 1): the live command reference is kept only between BeforeAttack
// and AfterAttack of one synchronous AttackCommand.Execute; it is never copied into clones (CopyMutableReferenceState) and not
// hashed. "A command is remembered" and its source's InstanceId are value state, cloned with the power and hashed.
[VersionExclusive("0.113.0")]
public sealed class QuietusPower : PowerModel
{
    public const string PowerId = "QUIETUS_POWER";

    public const int NoSource = -1;

    private AttackCommand? _liveCommand;

    public override string Id => PowerId;

    // :167-169
    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public bool HasRememberedCommand { get; private set; }

    public int RememberedSourceInstanceId { get; private set; } = NoSource;

    /// <summary>For tests: whether the transient command reference is held (it must be null outside one attack and in clones).</summary>
    public bool HoldsLiveCommand => _liveCommand != null;

    // :176-191
    public override void AfterArrowShot(CombatState cs, PlayerState owner, ArrowSlot? arrow, CardInstance? source)
    {
        if (arrow == null)
        {
            return;
        }
        if (source == null)
        {
            return;
        }
        if (!ReferenceEquals(owner, Owner))
        {
            return;
        }
        arrow.DestroyAfterImpaled = true;
    }

    // :194-222
    public override void BeforeAttack(CombatState cs, AttackCommand command)
    {
        if (!ReferenceEquals(command.Attacker, Owner))
        {
            return;
        }
        if (!command.DamageProps.IsPoweredAttack())
        {
            return;
        }
        if ((command.DamageProps & ValueProp.FromArrow) == 0)
        {
            return;
        }
        if (HasRememberedCommand)
        {
            return;
        }
        // :213-216 `ModelSource != null && !(ModelSource is CardModel)`: the sim's ModelSource is always a card or null.
        _liveCommand = command;
        HasRememberedCommand = true;
        RememberedSourceInstanceId = command.ModelSource?.InstanceId ?? NoSource;
    }

    // :225-245
    public override decimal ModifyDamageMultiplicative(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!ReferenceEquals(Owner, dealer))
        {
            return 1m;
        }
        if (!props.IsPoweredAttack())
        {
            return 1m;
        }
        if ((props & ValueProp.FromArrow) == 0)
        {
            return 1m;
        }
        // :240
        if (HasRememberedCommand && cardSource != null && (RememberedSourceInstanceId == NoSource || cardSource.InstanceId != RememberedSourceInstanceId))
        {
            return 1m;
        }
        return Amount;
    }

    // :248 (body :64-66)
    public override void AfterAttack(CombatState cs, AttackCommand command)
    {
        if (_liveCommand != null && ReferenceEquals(command, _liveCommand))
        {
            _liveCommand = null;
            PowerCmd.Remove(cs, this);
        }
    }

    // :262 (body :133-135)
    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (CombatStatus.ContainsById(participants, Owner))
        {
            PowerCmd.Remove(cs, this);
        }
    }

    protected override void CopyMutableReferenceState(PowerModel source)
    {
        _liveCommand = null;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(HasRememberedCommand);
        w.WriteInt32(RememberedSourceInstanceId);
    }
}

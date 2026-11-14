namespace Sts2Sim.Core.Powers;

/// <summary>
/// A card def whose arrow attacks scale Aim: v0.113.0 Models.Cards/HeavyShot.cs:52-55 `ModifyAimAmount(originalAmount) =>
/// originalAmount * DynamicVars["AimMultiplier"].BaseValue`. AIM_POWER calls it for a card source of that type
/// (Models.Powers/AimPower.cs:86-89, which tests `cardSource is HeavyShot`); HEAVY_SHOT is the only implementer in the game.
/// </summary>
public interface IModifyAimAmount
{
    decimal ModifyAimAmount(CardInstance card, decimal originalAmount);
}

// NEW in v0.113.0 (Fool). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/AimPower.cs (state machine
// :21-100, bodies :100-180), read through decompiled-d009478a Models.Powers/AimPower.cs (101 lines; line numbers below). "Aim is
// like Vigor but for Shootin'": + Amount on the owner's powered FromArrow damage. The first powered FromArrow attack the owner
// makes (from a card, or with no model source) is remembered with the Amount at its start; after that attack the remembered
// amount is spent (Aim gained during the attack is kept).
//
// Game quirk kept on purpose: the remembered command is never cleared (Data.commandToModify is only ever assigned, :61). If Aim
// survives the spend (Aim gained during the attack), BeforeAttack never remembers another command (:49-52) and the bonus is
// withheld from every other card source (:81-84) until the power is removed and re-applied (a new instance, new Data).
//
// Sim representation: the transient command reference is needed only between BeforeAttack and AfterAttack of one synchronous
// AttackCommand.Execute, so it is not copied into clones (CopyMutableReferenceState) and not hashed. What outlives the attack -
// "a command is remembered" and the identity of its model source - is kept as value state (HasRememberedCommand,
// RememberedSourceInstanceId) and hashed.
[VersionExclusive("0.113.0")]
public sealed class AimPower : PowerModel
{
    public const string PowerId = "AIM_POWER";

    public const int NoSource = -1;

    private AttackCommand? _liveCommand;

    public override string Id => PowerId;

    // :25-27
    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public bool HasRememberedCommand { get; private set; }

    public int RememberedSourceInstanceId { get; private set; } = NoSource;

    public int AmountWhenAttackStarted { get; private set; }

    // :34-64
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
        // :53-56 `ModelSource != null && !(ModelSource is CardModel)`: the sim's ModelSource is always a card or null.
        _liveCommand = command;
        HasRememberedCommand = true;
        RememberedSourceInstanceId = command.ModelSource?.InstanceId ?? NoSource;
        AmountWhenAttackStarted = Amount;
    }

    // :66-91
    public override decimal ModifyDamageAdditive(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!ReferenceEquals(Owner, dealer))
        {
            return 0m;
        }
        if (!props.IsPoweredAttack())
        {
            return 0m;
        }
        if ((props & ValueProp.FromArrow) == 0)
        {
            return 0m;
        }
        // :81-84 `cardSource != commandToModify.ModelSource` (a null model source never equals a card).
        if (HasRememberedCommand && cardSource != null && (RememberedSourceInstanceId == NoSource || cardSource.InstanceId != RememberedSourceInstanceId))
        {
            return 0m;
        }
        decimal num = Amount;
        if (cardSource != null && cardSource.Def is IModifyAimAmount modifier)
        {
            num = modifier.ModifyAimAmount(cardSource, num);
        }
        return num;
    }

    // :93-100
    public override void AfterAttack(CombatState cs, AttackCommand command)
    {
        if (_liveCommand != null && ReferenceEquals(command, _liveCommand))
        {
            // A command gets AfterAttack once, so dropping the reference changes nothing but what the power keeps alive.
            _liveCommand = null;
            PowerCmd.ModifyAmount(cs, this, -AmountWhenAttackStarted, null, null);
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
        w.WriteInt32(AmountWhenAttackStarted);
    }
}

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/TemporaryThornsPower.cs. Abstract temporary power that mirrors its amount into THORNS_POWER
// (silent applies), like TemporaryDexterityPower, but it ends when the OTHER side's turn ends (Owner.Side != side), and the
// granted Thorns is taken back with ModifyAmount (applier owner) only if the owner still has Thorns.
public abstract class TemporaryThornsPower : PowerModel, ITemporaryPower
{
    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public abstract string OriginModelId { get; }

    public string InternallyAppliedPowerId => ThornsPower.PowerId;

    // Models.Powers/TemporaryThornsPower.cs BeforeApplied (ThrowingPlayerChoiceContext)
    public override void BeforeApplied(CombatState cs, CreatureState target, decimal amount, CreatureState? applier, CardInstance? cardSource)
    {
        using var throwing = cs.Choice.PushContext(ChoiceContextKind.Throwing);
        PowerCmd.Apply<ThornsPower>(cs, target, amount, applier, cardSource, silent: true);
    }

    // Models.Powers/TemporaryThornsPower.cs AfterPowerAmountChanged
    public override void AfterPowerAmountChanged(CombatState cs, PowerModel power, decimal amount, CreatureState? applier, CardInstance? cardSource)
    {
        if (ReferenceEquals(power, this) && amount != Amount)
        {
            PowerCmd.Apply<ThornsPower>(cs, Owner, amount, applier, cardSource, silent: true);
        }
    }

    // Models.Powers/TemporaryThornsPower.cs AfterSideTurnEnd (state machine: Remove, then ModifyAmount(Thorns, -Amount))
    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (Owner.Side == side)
        {
            return;
        }
        int amount = Amount;
        PowerCmd.Remove(cs, this);
        var thorns = Owner.GetPower<ThornsPower>();
        if (thorns != null)
        {
            PowerCmd.ModifyAmount(cs, thorns, -amount, Owner, null);
        }
    }
}

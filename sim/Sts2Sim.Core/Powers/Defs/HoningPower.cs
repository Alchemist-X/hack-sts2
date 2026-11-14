namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/HoningPower.cs (31 lines).
// Buff, Counter (:11-13). ModifyDamageMultiplicative (:15-30): the owner deals powered attack damage (IsPoweredAttack) that has
// ValueProp.FromArrow -> x (1 + Amount / 100); anything else x 1.
[VersionExclusive("0.113.0")]
public sealed class HoningPower : PowerModel
{
    public const string PowerId = "HONING_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override decimal ModifyDamageMultiplicative(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!ReferenceEquals(dealer, Owner))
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
        return 1m + (decimal)Amount / 100m;
    }
}

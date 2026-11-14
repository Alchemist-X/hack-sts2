namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/DislikeYouPower.cs
// (122 lines), read through decompiled-d009478a Models.Powers/DislikeYouPower.cs. Debuff, Counter (:88-90).
// - ModifyDamageMultiplicative (:92-106): powered FromArrow damage TO the owner (any dealer) is multiplied by
//   1 + Amount / 100 (50 -> x1.5).
// - AfterSideTurnEnd (:110, body :54-56): removed at the end of the Player side's turn (whoever owns it).
[VersionExclusive("0.113.0")]
public sealed class DislikeYouPower : PowerModel
{
    public const string PowerId = "DISLIKE_YOU_POWER";

    public override string Id => PowerId;

    // :88-90
    public override PowerType Type => PowerType.Debuff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // :92-106
    public override decimal ModifyDamageMultiplicative(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!ReferenceEquals(target, Owner))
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

    // :110 (body :54-56)
    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (side == CombatSide.Player)
        {
            PowerCmd.Remove(cs, this);
        }
    }
}

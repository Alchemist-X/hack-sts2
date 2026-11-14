namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/SerratedArrowsPower.cs
// (35 lines). Buff, Counter (:13-15). ModifyDamageMultiplicative (:19-34): powered attack damage (IsPoweredAttack; FromArrow is NOT
// required) dealt by the owner or one of the owner's pets (`Owner.Pets`, the player's combat pet list = PlayerState.PetIds) to a
// target that has any IMPALED_POWER (any applier's) -> x (1 + Amount / 100); anything else x 1.
[VersionExclusive("0.113.0")]
public sealed class SerratedArrowsPower : PowerModel
{
    public const string PowerId = "SERRATED_ARROWS_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override decimal ModifyDamageMultiplicative(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
    {
        if (!props.IsPoweredAttack())
        {
            return 1m;
        }
        if (!ReferenceEquals(dealer, Owner) && !IsOwnersPet(dealer))
        {
            return 1m;
        }
        if (target == null || !target.HasPower<ImpaledPower>())
        {
            return 1m;
        }
        return 1m + (decimal)Amount / 100m;
    }

    private bool IsOwnersPet(CreatureState? dealer)
    {
        return dealer != null && Owner is PlayerState player && player.PetIds.Contains(dealer.CombatId);
    }
}

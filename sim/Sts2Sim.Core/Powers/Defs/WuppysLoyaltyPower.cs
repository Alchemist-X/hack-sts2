using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/WuppysLoyaltyPower.cs. Given (amount 1) to the
// WUPPY pet by the Wuppy relic. While the pet is alive, a powered attack aimed at its owner hits the pet BEFORE block
// (Hook.ModifyPreBlockDamageTarget, CreatureCmd.Damage pre-block step, v0.113.0 Commands/CreatureCmd.cs:3992-4004); the pet's
// overkill then goes to the owner's block and HP. A dead pet stays in combat (not hittable, keeps this power). The title's
// HasSeenOsty variable (:18-26) is presentation.
[VersionExclusive("0.113.0")]
public sealed class WuppysLoyaltyPower : PowerModel
{
    public const string PowerId = "WUPPYS_LOYALTY_POWER";

    public override string Id => PowerId;

    // :12-14
    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Single;

    // :28-43
    public override CreatureState? ModifyPreBlockDamageTarget(CombatState cs, CreatureState originalTarget, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer)
    {
        var owner = Owner;
        if (!ReferenceEquals(originalTarget, CombatStatus.PetOwnerOf(cs, owner)))
        {
            return target;
        }
        if (owner.IsDead)
        {
            return target;
        }
        if (!props.IsPoweredAttack())
        {
            return target;
        }
        return owner;
    }

    // :45-48
    public override bool ShouldAllowHitting(CombatState cs, CreatureState creature) => creature.IsAlive;

    // :50-57
    public override bool ShouldCreatureBeRemovedFromCombatAfterDeath(CombatState cs, CreatureState creature) => !ReferenceEquals(creature, Owner);

    // :59-62
    public override bool ShouldPowerBeRemovedAfterOwnerDeath() => false;
}

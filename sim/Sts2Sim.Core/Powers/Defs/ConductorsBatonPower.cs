using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: the CONDUCTORS_BATON relic). Ported from output/decompiled/v0.113.0/
// MegaCrit.Sts2.Core.Models.Powers/ConductorsBatonPower.cs (read through decompiled-d009478a Models.Powers/ConductorsBatonPower.cs).
// Buff, Single (:91-93). Powered attack damage to the owner is multiplied by DamageDecrease 0.75 (:95 CanonicalVars
// DynamicVar("DamageDecrease", 0.75m); ModifyDamageMultiplicative :97-109). Removed at the start of a side turn the owner
// takes part in (AfterSideTurnStart :55-57), i.e. it lasts through the enemy turn after it was gained. Sim powers carry no
// DynamicVarSet, so the var is the constant DamageDecrease (as COLOSSUS_POWER does).
[VersionExclusive("0.113.0")]
public sealed class ConductorsBatonPower : PowerModel
{
    public const string PowerId = "CONDUCTORS_BATON_POWER";

    public const string DamageDecreaseKey = "DamageDecrease";

    public const decimal DamageDecrease = 0.75m;

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Single;

    // ConductorsBatonPower.cs:97-109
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
        return DamageDecrease;
    }

    // ConductorsBatonPower.cs:55-57, :111
    public override void AfterSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (CombatStatus.ContainsById(participants, Owner))
        {
            PowerCmd.Remove(cs, this);
        }
    }
}

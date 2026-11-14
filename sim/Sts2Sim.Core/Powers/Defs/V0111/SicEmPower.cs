namespace Sts2Sim.Core.Powers;

// FROZEN COPY (v0.111.0 rules) of Powers/Defs/SicEmPower.cs as of commit 06a2c25 (pre-migration), class renamed.
// v0.111.0 Models.Powers/SicEmPower.cs: no InstanceType override (one stacked instance per owner). The current class is the
// v0.113.0 version with InstanceType InstancedPerApplier (Models.Powers/SicEmPower.cs:167 of v0.113.0), a prototype property.
[RulesUntil(GameVersions.V0111)]
public sealed class SicEmPowerV0111 : PowerModel
{
    public const string PowerId = "SIC_EM_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Debuff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void AfterDamageGiven(CombatState cs, CreatureState? dealer, DamageResult result, ValueProp props, CreatureState target, CardInstance? cardSource)
    {
        if (dealer is not MonsterState osty || !string.Equals(osty.MonsterId, CombatStatus.OstyMonsterId, StringComparison.Ordinal))
        {
            return;
        }
        var petOwner = CombatStatus.PetOwnerOf(cs, osty);
        var applier = GetApplier(cs);
        if (petOwner == null || applier == null || !ReferenceEquals(petOwner, applier) || !ReferenceEquals(target, Owner))
        {
            return;
        }
        OstyCmd.Summon(cs, petOwner, Amount, this);
    }

    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (CombatStatus.ContainsById(participants, Owner))
        {
            PowerCmd.Remove(cs, this);
        }
    }
}

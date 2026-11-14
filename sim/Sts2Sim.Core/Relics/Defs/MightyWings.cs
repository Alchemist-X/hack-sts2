namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/MightyWings.cs:18. Event relic (ShrineOfTheWarlord).
public sealed class MightyWings : RelicModel
{
    public const string RelicId = "MIGHTY_WINGS";

    public const string DamageThresholdKey = "DamageThreshold";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DynamicVar(DamageThresholdKey, 30m),
        new PowerVar<StrengthPower>(2m)
    };

    // Models.Relics/MightyWings.cs:109 (state machine :61-64): a powered attack by the owner (or its Osty) that deals at
    // least the threshold (blocked + unblocked) gives Strength, applier null.
    public override void AfterDamageGiven(CombatState cs, CreatureState? dealer, DamageResult result, ValueProp props, CreatureState target, CardInstance? cardSource)
    {
        if (!props.IsPoweredAttack() || dealer == null)
        {
            return;
        }
        if (!ReferenceEquals(dealer, Owner) && !ReferenceEquals(dealer, CombatStatus.GetOsty(cs, Owner)))
        {
            return;
        }
        if ((decimal)result.TotalDamage < DynamicVars[DamageThresholdKey].BaseValue)
        {
            return;
        }
        PowerCmd.Apply<StrengthPower>(cs, Owner, DynamicVars.Strength.BaseValue, null, null);
    }
}

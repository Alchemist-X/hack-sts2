namespace Sts2Sim.Core.Potions;

public sealed class Ambergris : PotionModel
{
    public const string PotionId = "AMBERGRIS";

    // v0.113.0: Apply<ExtraTurnPower> (Models.Potions/Ambergris.cs:92); was AMBERGRIS_POWER in v0.111.0.
    public const string AmbergrisPowerId = "EXTRA_TURN_POWER";

    // v0.111.0 Models.Potions/Ambergris.cs:92: Apply<AmbergrisPower> (hidden power, same extra-turn rule).
    public const string V0111AmbergrisPowerId = "AMBERGRIS_POWER";

    public static string PowerIdFor(bool isV0113) => isV0113 ? AmbergrisPowerId : V0111AmbergrisPowerId;

    public const string HealPercentKey = "HealPercent";

    public const decimal AmbergrisAmount = 1m;

    public override string Id => PotionId;

    public override PotionRarity Rarity => PotionRarity.Event;

    public override PotionUsage Usage => PotionUsage.AnyTime;

    public override TargetType TargetType => TargetType.AnyPlayer;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DynamicVar(HealPercentKey, 50m)
    };

    protected override void OnUse(RunState rs, CreatureState? target)
    {
        AssertValidForTargetedPotion(target);
        CreatureCmd.Heal(rs, target, (decimal)target.MaxHp * DynamicVars[HealPercentKey].BaseValue / 100m);
        var cs = rs.Combat;
        if (cs != null && cs.IsInProgress)
        {
            PowerCmd.Apply(cs, PowerRegistry.Create(PowerIdFor(rs.IsV0113)), target, AmbergrisAmount, Owner, null);
        }
    }
}

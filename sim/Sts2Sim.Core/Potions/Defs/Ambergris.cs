namespace Sts2Sim.Core.Potions;

public sealed class Ambergris : PotionModel
{
    public const string PotionId = "AMBERGRIS";

    // v0.113.0: Apply<ExtraTurnPower> (Models.Potions/Ambergris.cs:92); was AMBERGRIS_POWER in v0.111.0.
    public const string AmbergrisPowerId = "EXTRA_TURN_POWER";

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
            PowerCmd.Apply(cs, PowerRegistry.Create(AmbergrisPowerId), target, AmbergrisAmount, Owner, null);
        }
    }
}

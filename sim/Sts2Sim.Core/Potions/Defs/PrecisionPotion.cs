namespace Sts2Sim.Core.Potions;

// NEW in v0.113.0 (Fool potion pool, Common, Fool4Epoch; batch C3). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Potions/PrecisionPotion.cs (115 lines), read through decompiled-d009478a
// Models.Potions/PrecisionPotion.cs. Common, CombatOnly, AnyPlayer (:91-95). Vars (:97): PowerVar<AimPower>(21) (key "AimPower").
// OnUse (:57): AssertValidForTargetedPotion, then AIM_POWER 21 on the target, applier = the potion's owner, no card source.
// The splash VFX is UI. FoolPotionPool order is PRECISION_POTION, BOTTLED_SONG, CRYSTALLINE_EUPHORIA (GAPS.md section 9).
[VersionExclusive("0.113.0")]
public sealed class PrecisionPotion : PotionModel
{
    public const string PotionId = "PRECISION_POTION";

    public const decimal BaseAim = 21m;

    public override string Id => PotionId;

    public override PotionRarity Rarity => PotionRarity.Common;

    public override PotionUsage Usage => PotionUsage.CombatOnly;

    public override TargetType TargetType => TargetType.AnyPlayer;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AimPower>(BaseAim)
    };

    protected override void OnUse(RunState rs, CreatureState? target)
    {
        AssertValidForTargetedPotion(target);
        var cs = RequireCombat(rs);
        PowerCmd.Apply<AimPower>(cs, target!, DynamicVars[nameof(AimPower)].BaseValue, Owner, null);
    }
}

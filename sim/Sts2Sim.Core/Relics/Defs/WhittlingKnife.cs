namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0 (Fool relic pool, Uncommon, Fool6Epoch; batch C3). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/WhittlingKnife.cs (111 lines), read through decompiled-d009478a
// Models.Relics/WhittlingKnife.cs. Uncommon (:91). Vars (:93): PowerVar<AimPower>(5) (key "AimPower"). AfterShuffle (:98, state
// machine :56-59): the shuffler is the owner -> AIM_POWER 5 on the owner, applier = the owner, no card source. Flash is UI.
[VersionExclusive("0.113.0")]
public sealed class WhittlingKnife : RelicModel
{
    public const string RelicId = "WHITTLING_KNIFE";

    public const decimal BaseAim = 5m;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Uncommon;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AimPower>(BaseAim)
    };

    public override void AfterShuffle(CombatState cs, PlayerState shuffler)
    {
        if (!ReferenceEquals(shuffler, Owner))
        {
            return;
        }
        PowerCmd.Apply<AimPower>(cs, Owner, DynamicVars[nameof(AimPower)].BaseValue, Owner, null);
    }
}

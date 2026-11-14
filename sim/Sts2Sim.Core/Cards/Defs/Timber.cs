namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Timber.cs (the
// game class is not sealed; no subclass exists in the decompile): cost 3, Attack, Uncommon, AnyEnemy (:133-135), vars in order
// DamageVar 20 Move ("Damage") and DamageVar "OnKillDamage" 30 Move (:127-131), upgrade both +5 (:153-157).
// OnPlay: attack the target for Damage (:68); if any result of that attack killed its target (:88, Results.SelectMany.Any
// WasTargetKilled), attack all opponents for OnKillDamage (:90). Hit VFX are not ported.
[VersionExclusive("0.113.0")]
public sealed class Timber : CardDef
{
    public const string CardId = "TIMBER";
    public const int Cost = 3;
    public const decimal BaseDamage = 20m;
    public const decimal DamageUpgrade = 5m;
    public const string OnKillDamageKey = "OnKillDamage";
    public const decimal BaseOnKillDamage = 30m;
    public const decimal OnKillDamageUpgrade = 5m;

    public Timber()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    // Timber.cs:127-131
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new DamageVar(OnKillDamageKey, BaseOnKillDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var timber = play.Card;
        // Timber.cs:68
        var attackCommand = DamageCmd.Attack(cs, timber.Vars.Damage.BaseValue).FromCard(timber, play).Targeting(target).Execute();
        // Timber.cs:88
        if (attackCommand.Results.Any(r => r.WasTargetKilled))
        {
            // Timber.cs:90
            DamageCmd.Attack(cs, timber.Vars[OnKillDamageKey].BaseValue).FromCard(timber, play).TargetingAllOpponents().Execute();
        }
    }

    // Timber.cs:153-157
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars[OnKillDamageKey].UpgradeValueBy(OnKillDamageUpgrade);
    }
}

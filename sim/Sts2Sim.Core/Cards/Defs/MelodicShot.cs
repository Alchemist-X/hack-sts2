using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1; ported by the kernel integrator as the card that exercises both kernels: arrows K1-K8
// and melodies K9/K10). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/MelodicShot.cs: cost 1,
// Attack, Rare, AnyEnemy (:126), tag Shoot (:97-105). Vars (:117-123): DamageVar(12, Move | FromArrow),
// CalculationBaseVar(1), CalculationExtraVar(1), CalculatedHitCountVar("CalculatedHits") with multiplier
// MelodyCmd.MelodiesThisTurn(Owner). OnPlay (:54-61): DamageCmd.Attack(Damage.BaseValue).FromArrow().FromCard(this, cardPlay)
// .WithHitCount((int)CalculatedHits.Calculate(target)).Targeting(target), then ArrowCmd.ShootArrowAtTarget: with no available
// arrow no hit happens. The hit count is computed before the attack, so this play (a Shoot card, no melody tag) never counts
// itself. Upgrade (:145-149): cost -1, damage +1. ShouldGlowRedInternal, hover tips, anims and FX are UI. Batch C1 skips it.
[VersionExclusive("0.113.0")]
public sealed class MelodicShot : CardDef
{
    public const string CardId = "MELODIC_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 12m;
    public const decimal CalculationBase = 1m;
    public const decimal CalculationExtra = 1m;
    public const decimal DamageUpgrade = 1m;
    public const int CostUpgrade = -1;
    // MelodicShot.cs:95 `_calculatedHitsKey = "CalculatedHits"` (the game key; the CARD-01 comparator orders by it)
    public const string CalculatedHitsKey = "CalculatedHits";

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    // MelodicShot.cs:122 `MelodyCmd.MelodiesThisTurn(card.Owner)`
    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> MelodiesThisTurn =
        static (cs, card, _) => MelodyCmd.MelodiesThisTurn(cs, card.Owner);

    public MelodicShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow),
        new CalculationBaseVar(CalculationBase),
        new CalculationExtraVar(CalculationExtra),
        new CalculatedHitCountVar(CalculatedHitsKey).WithMultiplier(MelodiesThisTurn)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        int hitCount = (int)((CalculatedVar)card.Vars[CalculatedHitsKey]).Calculate(cs, card, target);
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).WithHitCount(hitCount).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

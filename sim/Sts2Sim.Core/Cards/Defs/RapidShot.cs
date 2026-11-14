using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/RapidShot.cs,
// read through decompiled-d009478a Models.Cards/RapidShot.cs: cost 1, Attack, Uncommon, AnyEnemy (:115), tag Shoot (:101). Vars
// (:108-112), in this order: DamageVar(3, Move | FromArrow), HitCountVar(3) (game key "HitCount"). Upgrade: HitCount +1 (:136).
// OnPlay (:60): DamageCmd.Attack(Damage.BaseValue).WithHitCount(HitCount.IntValue).FromArrow().FromCard(this, cardPlay)
// .Targeting(target), then ArrowCmd.ShootArrowAtTarget: all hits land before the impale; no arrow, no hit. Hit-count modifiers
// (THUMBSCREW) apply through the AttackCommand. OnlyPlayAnimOnce, anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class RapidShot : CardDef
{
    public const string CardId = "RAPID_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 3m;
    public const int BaseHitCount = 3;
    public const decimal HitCountUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public RapidShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow),
        new HitCountVar(BaseHitCount)
    };

    // RapidShot.cs:60
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).WithHitCount(card.Vars.HitCount.IntValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // RapidShot.cs:136
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.HitCount.UpgradeValueBy(HitCountUpgrade);
    }
}

using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/QuickShot.cs,
// read through decompiled-d009478a Models.Cards/QuickShot.cs: cost 0, Attack, Common, AnyEnemy (:109), tag Shoot (:99),
// DamageVar(10, Move | FromArrow) (:106), upgrade damage +3 (:130). OnPlay (:58): DamageCmd.Attack(Damage.BaseValue)
// .FromArrow().FromCard(this, cardPlay).Targeting(target), then ArrowCmd.ShootArrowAtTarget: with no available arrow the attack is
// not executed. ShouldGlowRedInternal, hover tips, anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class QuickShot : CardDef
{
    public const string CardId = "QUICK_SHOT";
    public const int Cost = 0;
    public const decimal BaseDamage = 10m;
    public const decimal DamageUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public QuickShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    // QuickShot.cs:58
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // QuickShot.cs:130
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

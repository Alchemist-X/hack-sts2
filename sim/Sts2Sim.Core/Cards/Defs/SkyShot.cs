using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/SkyShot.cs,
// read through decompiled-d009478a Models.Cards/SkyShot.cs: cost 1, Attack, Rare, AnyEnemy (:115), tag Shoot (:99), keywords Exhaust + Innate,
// DamageVar(30, Move | FromArrow) (:112), upgrade damage +10 (:136). OnPlay (:58): DamageCmd.Attack(Damage.BaseValue)
// .FromArrow().FromCard(this, cardPlay).Targeting(target), then ArrowCmd.ShootArrowAtTarget: with no available arrow the attack is
// not executed. ShouldGlowRedInternal, hover tips, anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class SkyShot : CardDef
{
    public const string CardId = "SKY_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 30m;
    public const decimal DamageUpgrade = 10m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    // SkyShot.cs:104-108 CanonicalKeywords { Exhaust, Innate }
    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust, CardKeyword.Innate });

    public SkyShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    // SkyShot.cs:58
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // SkyShot.cs:136
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

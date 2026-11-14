using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/DivineShot.cs,
// read through decompiled-d009478a Models.Cards/DivineShot.cs: cost 0, Attack, Ancient, AnyEnemy (:111), tag Shoot (:99), keywords Retain,
// DamageVar(40, Move | FromArrow) (:108), upgrade damage +10 (:132). OnPlay (:58): DamageCmd.Attack(Damage.BaseValue)
// .FromArrow().FromCard(this, cardPlay).Targeting(target), then ArrowCmd.ShootArrowAtTarget: with no available arrow the attack is
// not executed. ShouldGlowRedInternal, hover tips, anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class DivineShot : CardDef
{
    public const string CardId = "DIVINE_SHOT";
    public const int Cost = 0;
    public const decimal BaseDamage = 40m;
    public const decimal DamageUpgrade = 10m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    // DivineShot.cs:106 CanonicalKeywords { Retain }
    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Retain });

    public DivineShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Ancient, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    // DivineShot.cs:58
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // DivineShot.cs:132
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

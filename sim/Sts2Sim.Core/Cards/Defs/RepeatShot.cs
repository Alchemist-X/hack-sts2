using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/RepeatShot.cs,
// read through decompiled-d009478a Models.Cards/RepeatShot.cs: cost X (HasEnergyCostX :110, canonical cost 0 :117), Attack, Rare,
// AnyEnemy, tag Shoot (:105), DamageVar(15, Move | FromArrow) (:114), upgrade damage +5 (:138). OnPlay (:57-66):
// num = ResolveEnergyXValue(); only if num > 0, DamageCmd.Attack(Damage.BaseValue).WithHitCount(num).FromCard(this, cardPlay)
// .FromArrow().Targeting(target) through ArrowCmd.ShootArrowAtTarget. With X = 0 nothing happens: no arrow is spent and no
// AfterArrowShot fires. Anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class RepeatShot : CardDef
{
    public const string CardId = "REPEAT_SHOT";
    public const int Cost = 0;
    public const decimal BaseDamage = 15m;
    public const decimal DamageUpgrade = 5m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public RepeatShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy, costsX: true)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        int num = card.ResolveEnergyXValue(cs); // :57
        if (num > 0)
        {
            var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).WithHitCount(num).FromCard(card, play).FromArrow().Targeting(target);
            ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack); // :66
        }
    }

    // RepeatShot.cs:138
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

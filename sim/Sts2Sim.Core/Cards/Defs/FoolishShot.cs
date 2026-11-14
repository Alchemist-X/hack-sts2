using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool starter, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/FoolishShot.cs, read
// through decompiled-d009478a Models.Cards/FoolishShot.cs:15-45: cost 1, Attack, Basic, AnyEnemy, tag Shoot,
// DamageVar(15, Move | FromArrow), upgrade +5. OnPlay shoots an arrow with an attack command (FromArrow, FromCard, Targeting);
// with no available arrow nothing happens (ArrowCmd.ShootArrowAtTarget does not execute the command). ShouldGlowRedInternal
// (no arrow) and the hover tip are UI. Ported by the arrow-kernel owner (fool/kernel-arrow), so batch C1 skips it.
[VersionExclusive("0.113.0")]
public sealed class FoolishShot : CardDef
{
    public const string CardId = "FOOLISH_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 15m;
    public const decimal DamageUpgrade = 5m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public FoolishShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Basic, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    // FoolishShot.cs:30-39: DamageCmd.Attack(Damage.BaseValue).FromArrow().FromCard(this, cardPlay).Targeting(target), then
    // ArrowCmd.ShootArrowAtTarget(target, Owner, attackCommand).
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

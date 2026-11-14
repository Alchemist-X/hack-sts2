using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/HeavyShot.cs,
// read through decompiled-d009478a Models.Cards/HeavyShot.cs: cost 2, Attack, Common, AnyEnemy (:120), tag Shoot (:100). Vars
// (:113-117), in this order: DamageVar(20, Move | FromArrow), DynamicVar("AimMultiplier", 2). Upgrade damage +5 (:146).
// OnPlay (:59): DamageCmd.Attack(Damage.BaseValue).FromArrow().FromCard(this, cardPlay).Targeting(target), then
// ArrowCmd.ShootArrowAtTarget (no arrow, no attack). ModifyAimAmount (:139-142) `originalAmount * DynamicVars["AimMultiplier"]
// .BaseValue`: AIM_POWER calls it for a HEAVY_SHOT card source (AimPower.cs:86-89, `cardSource is HeavyShot`), here through
// IModifyAimAmount. The multiplier is not upgraded. Hover tips, glow, anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class HeavyShot : CardDef, IModifyAimAmount
{
    public const string CardId = "HEAVY_SHOT";
    public const int Cost = 2;
    public const decimal BaseDamage = 20m;
    public const decimal DamageUpgrade = 5m;
    // HeavyShot.cs `_aimMultiplierKey = "AimMultiplier"` (:116 value 2)
    public const string AimMultiplierKey = "AimMultiplier";
    public const decimal BaseAimMultiplier = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public HeavyShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow),
        new DynamicVar(AimMultiplierKey, BaseAimMultiplier)
    };

    // HeavyShot.cs:59
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // HeavyShot.cs:139-142
    public decimal ModifyAimAmount(CardInstance card, decimal originalAmount) => originalAmount * card.Vars[AimMultiplierKey].BaseValue;

    // HeavyShot.cs:146
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

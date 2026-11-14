using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool token, batch C1, Shoot; made by FLORESCENCE). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheShot.cs, read through decompiled-d009478a Models.Cards/TheShot.cs:
// cost 1, Attack, Token, AnyEnemy (:135), tag Shoot (:100). Vars (:127-132), in this order: CalculationBaseVar(0),
// ExtraDamageVar(10), CalculatedDamageVar(Move | FromArrow) with multiplier `((TheShot)card).CardsExhaustedByFlorescence`.
// Damage = 0 + ExtraDamage x CardsExhaustedByFlorescence. Upgrade: ExtraDamage +3 (:156). OnPlay (:59):
// DamageCmd.Attack(CalculatedDamage).FromArrow().FromCard(this, cardPlay).Targeting(target) through ArrowCmd.ShootArrowAtTarget
// (no arrow, no attack). BuffFromFlorescence(extraDamage) (:159-162) adds to the private mutable field
// CardsExhaustedByFlorescence; the sim keeps it in a CardExtraState (cloned, hashed). Hover tips, glow, anims and FX are UI.
[VersionExclusive("0.113.0")]
public sealed class TheShot : CardDef
{
    public const string CardId = "THE_SHOT";
    public const int Cost = 1;
    public const decimal CalculationBase = 0m;
    public const decimal BaseExtraDamage = 10m;
    public const decimal ExtraDamageUpgrade = 3m;
    // Card extra-state tag: listed in CardCanonicalTags.ExtraStateTags (unique, tested).
    public const ushort ExtraStateTag = CardCanonicalTags.TheShotState;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    // TheShot.cs:131 `((TheShot)card).CardsExhaustedByFlorescence`
    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> ExhaustedByFlorescence =
        static (_, card, _) => GetCardsExhaustedByFlorescence(card);

    public TheShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CalculationBaseVar(CalculationBase),
        new ExtraDamageVar(BaseExtraDamage),
        new CalculatedDamageVar(ValueProp.Move | ValueProp.FromArrow).WithMultiplier(ExhaustedByFlorescence)
    };

    public override CardExtraState? CreateExtraState() => new ShotState();

    // TheShot.cs:59
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, (c, t) => card.Vars.CalculatedDamage.Calculate(c, card, t)).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // TheShot.cs:156
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.ExtraDamage.UpgradeValueBy(ExtraDamageUpgrade);
    }

    // TheShot.cs:159-162
    public static void BuffFromFlorescence(CardInstance card, decimal extraDamage)
    {
        StateOf(card).CardsExhaustedByFlorescence += extraDamage;
    }

    public static decimal GetCardsExhaustedByFlorescence(CardInstance card) => StateOf(card).CardsExhaustedByFlorescence;

    private static ShotState StateOf(CardInstance card)
    {
        ArgumentNullException.ThrowIfNull(card);
        return card.Extra as ShotState ?? throw new ArgumentException($"{card} is not a {CardId}.", nameof(card));
    }

    private sealed class ShotState : CardExtraState
    {
        public decimal CardsExhaustedByFlorescence { get; set; }

        public override CardExtraState DeepClone() => (ShotState)MemberwiseClone();

        public override void WriteCanonical(CanonicalWriter w)
        {
            w.WriteTag(ExtraStateTag);
            w.WriteDecimal(CardsExhaustedByFlorescence);
        }
    }
}

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Anguish.cs:
// cost 1, Attack, Uncommon, AnyEnemy (:104). Vars CalculationBase 6, ExtraDamage 6, CalculatedDamage (Move) in that order
// (:96-100); the multiplier counts the combat history's CardGeneratedEntry rows whose creator is this card's owner and
// whose card is a SADNESS (:100). Upgrade +1 CalculationBase and +1 ExtraDamage (:123-126). OnPlay (:57): one attack of
// the CalculatedDamage on the target. A SADNESS made by a transform (MOURNING_BLOW, CardCmd.Transform) is a generated card
// too (Commands/CardCmd.cs:1497, 2152), so it counts.
[VersionExclusive("0.113.0")]
public sealed class Anguish : CardDef
{
    public const string CardId = "ANGUISH";
    public const int Cost = 1;
    public const decimal BaseDamage = 6m;
    public const decimal BaseExtraDamage = 6m;
    public const decimal Upgrade = 1m;

    // Anguish.cs:100: c.Creator == card.Owner && c.Card is Sadness
    public static readonly Func<CombatState, CardInstance, CreatureState?, decimal> SadnessGeneratedByOwner = static (cs, card, _) =>
    {
        int ownerId = card.Owner.CombatId;
        return cs.History.CountOf<CardGeneratedEntry>(c => c.CreatorId == ownerId && c.CardId == Sadness.CardId);
    };

    public Anguish()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    // Anguish.cs:96-100
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CalculationBaseVar(BaseDamage),
        new ExtraDamageVar(BaseExtraDamage),
        new CalculatedDamageVar(ValueProp.Move).WithMultiplier(SadnessGeneratedByOwner)
    };

    // Anguish.cs:57 DamageCmd.Attack(CalculatedDamage).FromCard.Targeting(target)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var anguish = play.Card;
        DamageCmd.Attack(cs, (c, t) => anguish.Vars.CalculatedDamage.Calculate(c, anguish, t)).FromCard(anguish, play).Targeting(target).Execute();
    }

    // Anguish.cs:123-126
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.CalculationBase.UpgradeValueBy(Upgrade);
        card.Vars.ExtraDamage.UpgradeValueBy(Upgrade);
    }
}

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/DislikeYou.cs (151
// lines), read through decompiled-d009478a Models.Cards/DislikeYou.cs. Cost 1, Attack, Uncommon, AnyEnemy (:127), no tag,
// DamageVar(8, Move) then PowerVar<DislikeYouPower>(50) (:120-123, key "DislikeYouPower"), upgrade +1 damage and +25 power
// (:146-149). OnPlay: a plain attack (:70, not FromArrow, so DISLIKE_YOU_POWER never boosts it), then apply DISLIKE_YOU_POWER
// to the target (:89, applier the owner). The arrow hover tip is UI.
[VersionExclusive("0.113.0")]
public sealed class DislikeYou : CardDef
{
    public const string CardId = "DISLIKE_YOU";
    public const int Cost = 1;
    public const decimal BaseDamage = 8m;
    public const decimal DamageUpgrade = 1m;
    public const string PowerKey = nameof(DislikeYouPower);
    public const decimal BasePower = 50m;
    public const decimal PowerUpgrade = 25m;

    public DislikeYou()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new PowerVar<DislikeYouPower>(BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute(); // :70
        PowerCmd.Apply<DislikeYouPower>(cs, target, card.Vars[PowerKey].BaseValue, CombatStatus.CardOwner(cs, card), card); // :89
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars[PowerKey].UpgradeValueBy(PowerUpgrade);
    }
}

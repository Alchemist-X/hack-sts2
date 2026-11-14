namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Nail.cs (204
// lines), read through decompiled-d009478a Models.Cards/Nail.cs. Cost 2, Attack, Rare, AnyEnemy (:180), DamageVar(20, Move)
// then DynamicVar("Power", 2) (:173-176), upgrade +5 damage and +1 Power (:199-202). OnPlay: ONLY if the target has any
// player's IMPALED_POWER (:76, ArrowCmd.CreatureIsImpaledByArrow, read before the hit): deal the damage (:78, plain attack),
// then apply Weak (:111) and Vulnerable (:122), Power each, applier the owner. On a target that is not impaled the card does
// nothing at all (no damage). ShouldGlowGoldInternal (:154-162) is UI.
[VersionExclusive("0.113.0")]
public sealed class Nail : CardDef
{
    public const string CardId = "NAIL";
    public const int Cost = 2;
    public const decimal BaseDamage = 20m;
    public const decimal DamageUpgrade = 5m;
    public const string PowerKey = "Power";
    public const decimal BasePower = 2m;
    public const decimal PowerUpgrade = 1m;

    public Nail()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new DynamicVar(PowerKey, BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        if (!ArrowCmd.CreatureIsImpaledByArrow(target)) // :76
        {
            return;
        }
        var owner = CombatStatus.CardOwner(cs, card);
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute(); // :78
        PowerCmd.Apply<WeakPower>(cs, target, card.Vars[PowerKey].BaseValue, owner, card); // :111
        PowerCmd.Apply<VulnerablePower>(cs, target, card.Vars[PowerKey].BaseValue, owner, card); // :122
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars[PowerKey].UpgradeValueBy(PowerUpgrade);
    }
}

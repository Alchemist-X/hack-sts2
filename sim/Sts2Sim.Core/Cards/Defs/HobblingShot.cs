using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/HobblingShot.cs,
// read through decompiled-d009478a Models.Cards/HobblingShot.cs: cost 1, Attack, Uncommon, AnyEnemy (:182), tag Shoot (:161).
// Vars (:175-179), in this order: DamageVar(13, Move | FromArrow), DynamicVar("Power", 1). Upgrade (:203-204): damage +1,
// Power +1. OnPlay (:73-123): the arrow attack through ArrowCmd.ShootArrowAtTarget (:81); only if it returned true (an arrow was
// shot, :118), WEAK_POWER Power (:122) and then VULNERABLE_POWER Power (:110, reached after the Weak await) on the target,
// applier = the owner's creature, cardSource = this card. With no arrow: no damage and no debuff. (PLAN.md 1.1 #36 says
// Vulnerable always and Weak only on a shot; the game source applies both only on a shot, Weak first.)
[VersionExclusive("0.113.0")]
public sealed class HobblingShot : CardDef
{
    public const string CardId = "HOBBLING_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 13m;
    public const decimal DamageUpgrade = 1m;
    // HobblingShot.cs `_powerKey = "Power"`
    public const string PowerKey = "Power";
    public const decimal BasePower = 1m;
    public const decimal PowerUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public HobblingShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow),
        new DynamicVar(PowerKey, BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        // HobblingShot.cs:81, :118
        if (ArrowCmd.ShootArrowAtTarget(cs, target, owner, attack))
        {
            decimal amount = card.Vars[PowerKey].BaseValue;
            PowerCmd.Apply<WeakPower>(cs, target, amount, owner, card);       // :122
            PowerCmd.Apply<VulnerablePower>(cs, target, amount, owner, card); // :110
        }
    }

    // HobblingShot.cs:203-204
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars[PowerKey].UpgradeValueBy(PowerUpgrade);
    }
}

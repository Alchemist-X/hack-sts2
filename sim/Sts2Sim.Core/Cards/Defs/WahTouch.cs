using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, Fool5Epoch, batch C4). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahTouch.cs (order read through decompiled-d009478a
// Models.Cards/WahTouch.cs OnPlay): cost 1, Attack, Common, AnyEnemy (:167), tag Wah (:159), vars Damage 6 Move,
// VulnerablePower 1 (:150-151), upgrade Damage +2, Vulnerable +1 (:188-189). OnPlay: one hit of Damage on the target (:114),
// then VULNERABLE Vulnerable on the target, applier the owner, source this card (:103). Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahTouch : CardDef
{
    public const string CardId = "WAH_TOUCH";
    public const int Cost = 1;
    public const decimal BaseDamage = 6m;
    public const decimal BaseVulnerable = 1m;
    public const decimal DamageUpgrade = 2m;
    public const decimal VulnerableUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah });

    public WahTouch()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new PowerVar<VulnerablePower>(BaseVulnerable)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var wahTouch = play.Card;
        // WahTouch.cs:114
        DamageCmd.Attack(cs, wahTouch.Vars.Damage.BaseValue).FromCard(wahTouch, play).Targeting(target).Execute();
        // WahTouch.cs:103
        PowerCmd.Apply<VulnerablePower>(cs, target, wahTouch.Vars.Vulnerable.BaseValue, wahTouch.Owner, wahTouch);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars.Vulnerable.UpgradeValueBy(VulnerableUpgrade);
    }
}

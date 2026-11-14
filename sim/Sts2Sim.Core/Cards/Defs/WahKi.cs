using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahKi.cs
// (order read through decompiled-d009478a Models.Cards/WahKi.cs OnPlay; GAPS.md section 7, R5): cost 1, Attack, Uncommon,
// AnyEnemy (:230), tags Wah, Ki (:212-213), vars Damage 2 Move, HitCount 2, Cards 1, Energy 1 in this order (:199-202),
// upgrade Damage +2 only (:251). OnPlay: Damage x HitCount hits on the target (:164; no FromArrow), then ENERGY_NEXT_TURN
// Energy on the owner (:153), then DRAW_CARDS_NEXT_TURN Cards on the owner (:131); applier the owner, source this card.
// Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahKi : CardDef
{
    public const string CardId = "WAH_KI";
    public const int Cost = 1;
    public const decimal BaseDamage = 2m;
    public const int BaseHitCount = 2;
    public const int BaseCards = 1;
    public const int BaseEnergy = 1;
    public const decimal DamageUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah, CardTag.Ki });

    public WahKi()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new HitCountVar(BaseHitCount),
        new CardsVar(BaseCards),
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var wahKi = play.Card;
        var owner = wahKi.Owner;
        // WahKi.cs:164
        DamageCmd.Attack(cs, wahKi.Vars.Damage.BaseValue).Targeting(target).WithHitCount(wahKi.Vars.HitCount.IntValue).FromCard(wahKi, play).Execute();
        // WahKi.cs:153
        PowerCmd.Apply<EnergyNextTurnPower>(cs, owner, wahKi.Vars.Energy.BaseValue, owner, wahKi);
        // WahKi.cs:131
        PowerCmd.Apply<DrawCardsNextTurnPower>(cs, owner, wahKi.Vars.Cards.BaseValue, owner, wahKi);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

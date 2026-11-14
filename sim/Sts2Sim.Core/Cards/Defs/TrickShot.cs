using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TrickShot.cs,
// read through decompiled-d009478a Models.Cards/TrickShot.cs: cost 1, Attack, Uncommon, AnyEnemy (:109), tag Shoot (:99),
// DamageVar(12, Move | FromArrow) (:106), upgrade damage +3 (:140). OnPlay (:58): the arrow attack through
// ArrowCmd.ShootArrowAtTarget (no arrow, no attack). GetResultLocationForCardPlay (:128-136): the base location, but a Discard
// result becomes Hand while the owner has an available arrow. The game asks for the result location once, before OnPlay
// (decompiled-d009478a Models/CardModel.cs:2043, OnPlayWrapper; the sim's CardCmd.OnPlayWrapper does the same), so the arrow it
// is about to shoot still counts: a TRICK_SHOT that shoots returns to the hand, one played with no available arrow is discarded.
[VersionExclusive("0.113.0")]
public sealed class TrickShot : CardDef
{
    public const string CardId = "TRICK_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 12m;
    public const decimal DamageUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public TrickShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    // TrickShot.cs:58
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromArrow().FromCard(card, play).Targeting(target);
        ArrowCmd.ShootArrowAtTarget(cs, target, CombatStatus.CardOwner(cs, card), attack);
    }

    // TrickShot.cs:128-136
    public override CardLocation GetResultLocationForCardPlay(CombatState cs, CardInstance card)
    {
        var location = base.GetResultLocationForCardPlay(cs, card);
        if (location.PileType == PileType.Discard && ArrowCmd.PlayerHasAnyArrows(CombatStatus.CardOwner(cs, card)))
        {
            location = location with { PileType = PileType.Hand };
        }
        return location;
    }

    // TrickShot.cs:140
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

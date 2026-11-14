namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/MourningBlow.cs:
// cost 0, Attack, Common, AnyEnemy (:98). Var Damage 10 (Move) (:93); upgrade +5 (:127-129). OnPlay: one attack on the
// target (:52), then on the last play of the series (cardPlay.IsLastInSeries, :71) TransformIntoAfterPlay = a new SADNESS
// (Fool kernel K11: after AfterCardPlayed the card is transformed in place and the replacement goes to the result pile).
// GetResultLocationForCardPlay (:116-124): the base location, with Discard changed to Hand (Exhaust and None stay).
[VersionExclusive("0.113.0")]
public sealed class MourningBlow : CardDef
{
    public const string CardId = "MOURNING_BLOW";
    public const int Cost = 0;
    public const decimal BaseDamage = 10m;
    public const decimal DamageUpgrade = 5m;

    public MourningBlow()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    // MourningBlow.cs:93
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        // MourningBlow.cs:52
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute();
        // MourningBlow.cs:71-73
        if (play.IsLastInSeries)
        {
            card.TransformIntoAfterPlay = cs.CreateCard(Sadness.CardId, card.Owner);
        }
    }

    // MourningBlow.cs:116-124
    public override CardLocation GetResultLocationForCardPlay(CombatState cs, CardInstance card)
    {
        var location = base.GetResultLocationForCardPlay(cs, card);
        return location.PileType == PileType.Discard ? location with { PileType = PileType.Hand } : location;
    }

    // MourningBlow.cs:127-129
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

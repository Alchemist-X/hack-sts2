namespace Sts2Sim.Core.Cards;

public sealed class HelixDrill : CardDef
{
    public const string CardId = "HELIX_DRILL";
    public const int Cost = 0;
    public const decimal BaseDamage = 3m;
    public const decimal DamageUpgrade = 2m;
    public const string CalculatedHitsKey = "CalculatedHits";

    public static readonly Func<CombatState, CardInstance, CreatureState?, decimal> EnergySpentThisTurn = static (cs, card, _) =>
    {
        var pile = card.GetCombatPile(cs);
        if (pile == null)
        {
            return 0m;
        }
        int ownerId = card.Owner.CombatId;
        int num = cs.History.SumThisTurn<EnergySpentEntry>(cs, c => c.Amount, e => e.Stamp.ActorId == ownerId);
        if (!cs.IsV0113)
        {
            // v0.111.0 Models.Cards/HelixDrill.cs:109-112: while the card is in the Play pile, subtract its modified cost
            if (pile.Type == PileType.Play)
            {
                num -= card.EnergyCost.GetWithModifiers(cs, card, CostModifiers.All);
            }
            return num;
        }
        // v0.113.0 (Models.Cards/HelixDrill.cs:109-113): while this card's own play is in flight (started this turn, not
        // finished), subtract the energy that play actually spent (was: the card's modified cost while in the Play pile)
        var started = cs.History.LastOf<CardPlayStartedEntry>(e => e.HappenedThisTurn(cs) && e.Stamp.ActorId == ownerId && e.CardPlay.IsPlayOf(card));
        if (started is { } current
            && !cs.History.AnyThisTurn<CardPlayFinishedEntry>(cs, e => e.Stamp.ActorId == ownerId && e.CardPlay.PlayId == current.CardPlay.PlayId))
        {
            num -= current.CardPlay.Resources.EnergySpent;
        }
        return num;
    };

    public HelixDrill()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CalculationBaseVar(0m),
        new CalculationExtraVar(1m),
        new CalculatedVar(CalculatedHitsKey).WithMultiplier(EnergySpentThisTurn)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var helixDrill = play.Card;
        int hitCount = (int)((CalculatedVar)helixDrill.Vars[CalculatedHitsKey]).Calculate(cs, helixDrill, target);
        DamageCmd.Attack(cs, helixDrill.Vars.Damage.BaseValue).WithHitCount(hitCount).FromCard(helixDrill, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

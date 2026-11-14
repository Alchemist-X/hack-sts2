namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Colorless pool). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/MyShinies.cs:
// Damage 1 x floor(Gold / GoldVar) hits (:39-40, :95-101), GoldVar 20 (-10 on upgrade, :124). The game's
// CalculatedHitCountVar is a kernel type (batch 1); until it lands this uses the CalculatedVar the sim's HelixDrill uses
// for the same "CalculatedHits" key. IsAllowedInBlitz => false (:93) has no sim virtual (Blitz mode is not ported).
[VersionExclusive("0.113.0")]
public sealed class MyShinies : CardDef
{
    public const string CardId = "MY_SHINIES";
    public const int Cost = 1;
    public const decimal BaseDamage = 1m;
    public const int BaseGold = 20;
    public const decimal GoldUpgrade = -10m;
    public const string CalculatedHitsKey = "CalculatedHits";

    public static readonly Func<CombatState, CardInstance, CreatureState?, decimal> GoldOverGoldVar = static (_, card, _) =>
        card.Owner.Gold / card.Vars[GoldVar.DefaultName].BaseValue;

    public MyShinies()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CalculationBaseVar(0m),
        new GoldVar(BaseGold),
        new CalculationExtraVar(1m),
        new CalculatedVar(CalculatedHitsKey).WithMultiplier(GoldOverGoldVar)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var myShinies = play.Card;
        int hitCount = (int)((CalculatedVar)myShinies.Vars[CalculatedHitsKey]).Calculate(cs, myShinies, target);
        DamageCmd.Attack(cs, myShinies.Vars.Damage.BaseValue).WithHitCount(hitCount).FromCard(myShinies, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[GoldVar.DefaultName].UpgradeValueBy(GoldUpgrade);
    }
}

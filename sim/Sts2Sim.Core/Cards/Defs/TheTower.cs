using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheTower.cs:52,:89-99,:120.
// Damage = CalculationBase 0 + ExtraDamage 2 (+1 upgraded) x RunState.TotalFloor.
[VersionExclusive("0.113.0")]
public sealed class TheTower : CardDef
{
    public const string CardId = "THE_TOWER";
    public const int Cost = 0;
    public const decimal CalculationBase = 0m;
    public const decimal ExtraDamage = 2m;
    public const decimal ExtraDamageUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> TotalFloor = static (cs, _, _) => cs.Run.TotalFloor;

    public TheTower()
        : base(CardId, Cost, CardType.Attack, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CalculationBaseVar(CalculationBase),
        new ExtraDamageVar(ExtraDamage),
        new CalculatedDamageVar(ValueProp.Move).WithMultiplier(TotalFloor)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var theTower = play.Card;
        var calculatedDamage = theTower.Vars.CalculatedDamage;
        DamageCmd.Attack(cs, (c, t) => calculatedDamage.Calculate(c, theTower, t)).FromCard(theTower, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.ExtraDamage.UpgradeValueBy(ExtraDamageUpgrade);
    }
}

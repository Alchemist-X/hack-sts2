namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/SteadyCadence.cs:
// cost 1, Attack, Uncommon, AnyEnemy (:136), no tag. Vars (:127-133): DamageVar(10, Move), CalculationBaseVar(0),
// CalculationExtraVar(1), CalculatedVar("CalculatedCards") with multiplier MelodyCmd.MelodiesThisTurn(card.Owner). OnPlay
// (:69-89): attack the target with Damage (cast animation not ported), then draw CalculatedCards.Calculate(target) = melodies
// played this turn, computed after the attack. Upgrade (:155-158): Damage +3.
[VersionExclusive("0.113.0")]
public sealed class SteadyCadence : CardDef
{
    public const string CardId = "STEADY_CADENCE";
    public const int Cost = 1;
    public const decimal BaseDamage = 10m;
    public const decimal CalculationBase = 0m;
    public const decimal CalculationExtra = 1m;
    public const decimal DamageUpgrade = 3m;
    // SteadyCadence.cs `_calculatedCardsKey = "CalculatedCards"` (read through decompiled-d009478a SteadyCadence.cs:16)
    public const string CalculatedCardsKey = "CalculatedCards";

    // SteadyCadence.cs:132 `MelodyCmd.MelodiesThisTurn(card.Owner)`
    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> MelodiesThisTurn =
        static (cs, card, _) => MelodyCmd.MelodiesThisTurn(cs, card.Owner);

    public SteadyCadence()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CalculationBaseVar(CalculationBase),
        new CalculationExtraVar(CalculationExtra),
        new CalculatedVar(CalculatedCardsKey).WithMultiplier(MelodiesThisTurn)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // SteadyCadence.cs:69
        var card = play.Card;
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute(); // SteadyCadence.cs:70-87
        CardPileCmd.Draw(cs, ((CalculatedVar)card.Vars[CalculatedCardsKey]).Calculate(cs, card, target), card.Owner); // SteadyCadence.cs:89
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade); // SteadyCadence.cs:157
    }
}

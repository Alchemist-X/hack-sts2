namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Simpleton.cs:
// cost 2, Power, Rare, Self (:111-113), var PowerVar<SimpletonPower> 1 (key "SimpletonPower", :109), upgrade cost -1 (:130-133).
// OnPlay (:80): SIMPLETON_POWER of the var's BaseValue on the owner, applier the owner, source this card. SIMPLETON_POWER was
// ported earlier (Powers/Defs/SimpletonPower.cs) and checked against Models.Powers/SimpletonPower.cs for this batch.
// The PowerUp animation is not ported.
[VersionExclusive("0.113.0")]
public sealed class Simpleton : CardDef
{
    public const string CardId = "SIMPLETON";
    public const int Cost = 2;
    public const int CostUpgrade = -1;
    public const string PowerKey = "SimpletonPower";
    public const decimal BasePower = 1m;

    public Simpleton()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    // Simpleton.cs:109
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<SimpletonPower>(BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var simpleton = play.Card;
        PowerCmd.Apply<SimpletonPower>(cs, simpleton.Owner, simpleton.Vars[PowerKey].BaseValue, simpleton.Owner, simpleton); // Simpleton.cs:80
    }

    // Simpleton.cs:130-133
    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
    }
}

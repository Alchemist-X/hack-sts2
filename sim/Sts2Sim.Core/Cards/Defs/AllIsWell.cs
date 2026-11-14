namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/AllIsWell.cs:
// cost 1, Power, Uncommon, Self (:91). Var AllIsWellPower 4 (:88); upgrade +1 (:109-111). OnPlay (:48): ALL_IS_WELL_POWER of
// that amount on the owner, applier the owner, card source this card.
[VersionExclusive("0.113.0")]
public sealed class AllIsWell : CardDef
{
    public const string CardId = "ALL_IS_WELL";
    public const int Cost = 1;
    public const string PowerVarName = "AllIsWellPower";
    public const decimal BasePower = 4m;
    public const decimal PowerUpgrade = 1m;

    public AllIsWell()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // AllIsWell.cs:88
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AllIsWellPower>(BasePower)
    };

    // AllIsWell.cs:48
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        PowerCmd.Apply<AllIsWellPower>(cs, card.Owner, card.Vars[PowerVarName].BaseValue, card.Owner, card);
    }

    // AllIsWell.cs:109-111
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerVarName].UpgradeValueBy(PowerUpgrade);
    }
}

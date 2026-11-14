namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Ecstasy.cs:
// cost 2, Power, Rare, Self (:120). Var Cards 1 (:117); upgrade: cost -1 (:138-140). OnPlay (:82, after SFX and anim
// :65-66): ECSTASY_POWER Cards on the owner, applier the owner, card source this card.
[VersionExclusive("0.113.0")]
public sealed class Ecstasy : CardDef
{
    public const string CardId = "ECSTASY";
    public const int Cost = 2;
    public const int BaseCards = 1;
    public const int CostUpgrade = -1;

    public Ecstasy()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    // Ecstasy.cs:117
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    // Ecstasy.cs:82
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        PowerCmd.Apply<EcstasyPower>(cs, card.Owner, card.Vars.Cards.BaseValue, card.Owner, card);
    }

    // Ecstasy.cs:138-140
    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
    }
}

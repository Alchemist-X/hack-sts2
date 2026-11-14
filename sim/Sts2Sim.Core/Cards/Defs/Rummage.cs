namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Rummage.cs:
// cost 1, Skill, Uncommon, Self (:115). Var Cards 3 (:112); upgrade +1 (:133-135). OnPlay: draw Cards (:64), then one new
// SADNESS into the hand with the owner as creator (:80-81).
[VersionExclusive("0.113.0")]
public sealed class Rummage : CardDef
{
    public const string CardId = "RUMMAGE";
    public const int Cost = 1;
    public const int BaseCards = 3;
    public const decimal CardsUpgrade = 1m;

    public Rummage()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // Rummage.cs:112
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        // Rummage.cs:64
        CardPileCmd.Draw(cs, card.Vars.Cards.BaseValue, owner);
        // Rummage.cs:80-81
        var sadness = cs.CreateCard(Sadness.CardId, owner);
        CardPileCmd.AddGeneratedCardToCombat(cs, sadness, PileType.Hand, owner);
    }

    // Rummage.cs:133-135
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

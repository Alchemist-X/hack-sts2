using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheHierophant.cs:
// cost 0, Skill, Token, Self (:113-115), Exhaust (:109), var CardsVar 3 (key "Cards", :111), upgrade +1 (:131-134).
// OnPlay: Cards distinct cards from the unlocked Colorless pool (GetDistinctForCombat on CombatCardGeneration, :51); for each in
// order: cost -1 this turn or until played (:71), then add it to the hand as a generated card (:72).
[VersionExclusive("0.113.0")]
public sealed class TheHierophant : CardDef
{
    public const string CardId = "THE_HIEROPHANT";
    public const int Cost = 0;
    public const int BaseCards = 3;
    public const decimal CardsUpgrade = 1m;
    public const int CostChange = -1;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheHierophant()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // TheHierophant.cs:111
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theHierophant = play.Card;
        var owner = theHierophant.Owner;
        var rs = cs.Run;
        // TheHierophant.cs:51
        var options = CardPools.Colorless.GetUnlockedCards(rs.Unlocks, CardPools.MultiplayerConstraintFor(rs));
        var list = CardFactory.GetDistinctForCombat(cs, owner, options, theHierophant.Vars.Cards.IntValue, rs.Rng.CombatCardGeneration).ToList();
        foreach (var item in list)
        {
            item.EnergyCost.AddThisTurnOrUntilPlayed(CostChange); // TheHierophant.cs:71
            CardPileCmd.AddGeneratedCardToCombat(cs, item, PileType.Hand, owner); // TheHierophant.cs:72
        }
    }

    // TheHierophant.cs:131-134
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

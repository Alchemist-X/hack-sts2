using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheHighPriestess.cs:46,:80-89,:109.
[VersionExclusive("0.113.0")]
public sealed class TheHighPriestess : CardDef
{
    public const string CardId = "THE_HIGH_PRIESTESS";
    public const int Cost = 0;
    public const int BaseCards = 4;
    public const decimal CardsUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust, CardKeyword.Retain });

    public TheHighPriestess()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theHighPriestess = play.Card;
        CardPileCmd.Draw(cs, theHighPriestess.Vars.Cards.BaseValue, theHighPriestess.Owner);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheHermit.cs:
// cost 0, Skill, Token, Self (:204-206), Exhaust (:198), var CardsVar 2 (key "Cards", :202), upgrade +1 (:223-226).
// OnPlay: FromHandForDiscard with the discard prompt, 1 card, no filter, source this card (:80); each picked card is exhausted
// if it is a Curse (:121-123), discarded otherwise (:133); then draw Cards (:157).
[VersionExclusive("0.113.0")]
public sealed class TheHermit : CardDef
{
    public const string CardId = "THE_HERMIT";
    public const int Cost = 0;
    public const int BaseCards = 2;
    public const decimal CardsUpgrade = 1m;
    public const int DiscardCount = 1;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheHermit()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // TheHermit.cs:202
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theHermit = play.Card;
        var owner = theHermit.Owner;
        var prefs = new CardSelectorPrefs(CardSelectorPrefs.DiscardSelectionPrompt, DiscardCount);
        // TheHermit.cs:80 (the selection is materialised before any card moves)
        var picked = CardSelectCmd.FromHandForDiscard(cs, owner, prefs, null, ChoiceSource.For(theHermit, "OnPlay")).ToList();
        foreach (var current in picked)
        {
            if (current.Type == CardType.Curse)
            {
                CardCmd.Exhaust(cs, current); // TheHermit.cs:121-123
            }
            else
            {
                CardCmd.Discard(cs, current); // TheHermit.cs:133
            }
        }
        CardPileCmd.Draw(cs, theHermit.Vars.Cards.BaseValue, owner); // TheHermit.cs:157
    }

    // TheHermit.cs:223-226
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

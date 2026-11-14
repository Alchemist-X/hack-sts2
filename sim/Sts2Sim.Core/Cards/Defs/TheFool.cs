using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheFool.cs:
// cost 0, Skill, Token, Self (:106-108), Exhaust (:102), var CardsVar 2 (key "Cards", :104), upgrade +1 (:125-128).
// OnPlay (:63-72), Cards times: take the hand cards without Unplayable (CardModel.Keywords = all keyword sources), StableShuffle
// them on CombatCardSelection and take the first; if there is none, StableShuffle the whole hand on the same stream and take
// the first (a second draw from the stream); if a card was found, auto-play it with no target. The hand is re-read each time.
[VersionExclusive("0.113.0")]
public sealed class TheFool : CardDef
{
    public const string CardId = "THE_FOOL";
    public const int Cost = 0;
    public const int BaseCards = 2;
    public const decimal CardsUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheFool()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // TheFool.cs:104
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theFool = play.Card;
        var owner = theFool.Owner;
        // TheFool.cs:63 `i < DynamicVars.Cards.BaseValue`
        for (int i = 0; i < theFool.Vars.Cards.BaseValue; i++)
        {
            // TheFool.cs:65
            var cardModel = owner.Hand.Cards
                .Where(c => !c.HasKeywordInCombat(cs, CardKeyword.Unplayable))
                .ToList()
                .StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs))
                .FirstOrDefault();
            if (cardModel == null)
            {
                // TheFool.cs:66-68
                cardModel = owner.Hand.Cards.ToList().StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs)).FirstOrDefault();
            }
            if (cardModel != null)
            {
                CardCmd.AutoPlay(cs, cardModel, null); // TheFool.cs:72
            }
        }
    }

    // TheFool.cs:125-128
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

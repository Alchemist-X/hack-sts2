using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/KiChant.cs
// (369 lines; the OnPlay state machine :21-310 is complete but hard to read, so the logic was read through decompiled-d009478a
// Models.Cards/KiChant.cs; GAPS.md section 10). Cost 1, Skill, Common, Self (:347), tag Ki (:325-331), CardsVar(3) (:334),
// upgrade Cards +1 (:365-368). OnPlay, after the melody VFX (:137, not ported); count = Cards:
//   1. draw pile empty: CardPileCmd.ShuffleIfNecessary (:248-250);
//      else if draw count < count and the discard pile has cards (:260): remember the draw pile, CardPileCmd.Shuffle (:263),
//      then CardPileCmd.Add(remembered cards still in the draw pile, reversed, to the draw pile at Top) (:284), so the cards
//      that were in the draw pile are back on top in their old order and the shuffled discard lies under them;
//   2. topCards = the first `count` cards of the draw pile (:225); none: stop;
//   3. CardSelectCmd.FromCombatPile(draw pile, prefs(SelectionScreenPrompt, 1), filter topCards.Contains) (:226-233): one pick
//      (auto-picked when only one card qualifies), each picked card to the hand (:189);
//   4. CardCmd.Discard(topCards except picked, still in the draw pile) (:208).
[VersionExclusive("0.113.0")]
public sealed class KiChant : CardDef
{
    public const string CardId = "KI_CHANT";
    public const int Cost = 1;
    public const int BaseCards = 3;
    public const decimal CardsUpgrade = 1m;
    public const int SelectCount = 1;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Ki });

    public KiChant()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var kiChant = play.Card;
        var owner = kiChant.Owner;
        int count = kiChant.Vars.Cards.IntValue;
        var drawPile = owner.DrawPile;
        if (drawPile.Count == 0)
        {
            CardPileCmd.ShuffleIfNecessary(cs, owner); // KiChant.cs:248-250
        }
        else if (drawPile.Count < count && owner.DiscardPile.Count > 0) // KiChant.cs:260
        {
            var alreadyInDraw = new List<CardInstance>(drawPile.Cards);
            CardPileCmd.Shuffle(cs, owner); // KiChant.cs:263
            var requeue = new List<CardInstance>(alreadyInDraw.Count);
            for (int i = alreadyInDraw.Count - 1; i >= 0; i--)
            {
                if (drawPile.Contains(alreadyInDraw[i]))
                {
                    requeue.Add(alreadyInDraw[i]);
                }
            }
            CardPileCmd.Add(cs, requeue, drawPile, CardPilePosition.Top); // KiChant.cs:284 (Where(c.Pile == drawPile).Reverse())
        }
        var topCards = new List<CardInstance>(drawPile.Cards.Take(count)); // KiChant.cs:225
        if (topCards.Count == 0)
        {
            return;
        }
        var prefs = new CardSelectorPrefs(SelectionScreenPromptKey, SelectCount);
        var picked = CardSelectCmd.FromCombatPile(cs, drawPile, owner, prefs, topCards.Contains, ChoiceSource.For(kiChant, "OnPlay")).ToList(); // KiChant.cs:226-233
        foreach (var card in picked)
        {
            CardPileCmd.Add(cs, card, PileType.Hand); // KiChant.cs:189
        }
        var rest = new List<CardInstance>(topCards.Count);
        foreach (var card in topCards)
        {
            if (!picked.Contains(card) && drawPile.Contains(card))
            {
                rest.Add(card);
            }
        }
        CardCmd.Discard(cs, rest); // KiChant.cs:208
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade); // KiChant.cs:367
    }
}

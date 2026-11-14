namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Florescence.cs,
// read through decompiled-d009478a Models.Cards/Florescence.cs: cost 0, Skill, Rare, Self (:157), keyword Exhaust (:152), no vars
// (:154). No OnUpgrade override: the upgrade only marks the card upgraded (it then creates an upgraded THE_SHOT).
// OnPlay (:71-117): list = the owner's AllCards (piles Hand, Draw, Discard, Exhaust, Play in that order,
// Entities.Players/PlayerCombatState.cs:117) with the Shoot tag that are not in the exhaust pile, snapshotted (ToList, :71);
// count = list.Count; each card is exhausted in that order (CardCmd.Exhaust, :92). Then a new THE_SHOT is created for the owner
// (:111), upgraded if this card is (:112-114), BuffFromFlorescence(count) (:116), and added to the hand as a generated card
// (CardPileCmd.AddGeneratedCardToCombat(theShot, Hand, owner), :117). The count is the snapshot size, so cards that an exhaust
// trigger moved elsewhere still count.
[VersionExclusive("0.113.0")]
public sealed class Florescence : CardDef
{
    public const string CardId = "FLORESCENCE";
    public const int Cost = 0;

    private static readonly IReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Florescence()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        // :71 `AllCards.Where(c => c.Tags.Contains(Shoot) && c.Pile.Type != PileType.Exhaust).ToList()`
        var list = new List<CardInstance>();
        var piles = owner.AllPiles;
        for (int p = 0; p < piles.Count; p++)
        {
            var pile = piles[p];
            if (ReferenceEquals(pile, owner.ExhaustPile))
            {
                continue;
            }
            var cards = pile.Cards;
            for (int i = 0; i < cards.Count; i++)
            {
                if (cards[i].HasTag(CardTag.Shoot))
                {
                    list.Add(cards[i]);
                }
            }
        }
        int count = list.Count;
        // :92
        for (int i = 0; i < list.Count; i++)
        {
            CardCmd.Exhaust(cs, list[i]);
        }
        // :111-117
        var theShot = cs.CreateCard(TheShot.CardId, owner);
        if (card.IsUpgraded)
        {
            CardCmd.Upgrade(cs, theShot);
        }
        TheShot.BuffFromFlorescence(theShot, count);
        CardPileCmd.AddGeneratedCardToCombat(cs, theShot, PileType.Hand, owner);
    }
}

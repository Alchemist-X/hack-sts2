using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheWorld.cs:46-49,:83-88,:107.
[VersionExclusive("0.113.0")]
public sealed class TheWorld : CardDef
{
    public const string CardId = "THE_WORLD";
    public const int Cost = 0;
    public const int BaseCards = 5;
    public const decimal CardsUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheWorld()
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
        var theWorld = play.Card;
        var owner = theWorld.Owner;
        // TheWorld.cs:46-49: up to Cards random discard-pile cards, capped by free hand slots, move to the hand.
        int room = CardPileCmd.MaxCardsInHand - owner.Hand.Cards.Count;
        int count = Math.Max(0, Math.Min(theWorld.Vars.Cards.IntValue, room));
        var cards = owner.DiscardPile.Cards.TakeRandom(count, cs.Rng.CombatCardSelection).ToList();
        CardPileCmd.Add(cs, cards, PileType.Hand);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WheelOfFortune.cs:63-76,:116-119,:139.
[VersionExclusive("0.113.0")]
public sealed class WheelOfFortune : CardDef
{
    public const string CardId = "WHEEL_OF_FORTUNE";
    public const int Cost = 0;
    public const int BaseCards = 7;
    public const decimal CardsUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public WheelOfFortune()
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
        var wheelOfFortune = play.Card;
        var owner = wheelOfFortune.Owner;
        var cards = owner.Hand.Cards;
        if (cards.Count > 0)
        {
            // WheelOfFortune.cs:63-66: discard the whole hand, then draw Cards.
            CardCmd.DiscardAndDraw(cs, cards, wheelOfFortune.Vars.Cards.IntValue);
            return;
        }

        // WheelOfFortune.cs:76: empty hand -> plain draw.
        CardPileCmd.Draw(cs, wheelOfFortune.Vars.Cards.BaseValue, owner);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

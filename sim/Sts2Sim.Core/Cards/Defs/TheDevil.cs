using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheDevil.cs
// (read through decompiled-d009478a Models.Cards/TheDevil.cs; GAPS.md section 10): cost 0, Skill, Token, Self (:147-149),
// Exhaust (:145), no vars, empty OnUpgrade. OnPlay: snapshot the hand (:69), exhaust each snapshot card in order (:89), then
// AutoPlayFromDrawPile(count = snapshot size, Top, forceExhaust false) with a modification that upgrades each picked card when
// this card is upgraded (:108-112). The modification reads IsUpgraded when it runs (after the exhausts), as the closure does.
[VersionExclusive("0.113.0")]
public sealed class TheDevil : CardDef
{
    public const string CardId = "THE_DEVIL";
    public const int Cost = 0;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheDevil()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theDevil = play.Card;
        var owner = theDevil.Owner;
        var cards = owner.Hand.Cards.ToList(); // TheDevil.cs:69
        foreach (var current in cards)
        {
            CardCmd.Exhaust(cs, current); // TheDevil.cs:89
        }
        // TheDevil.cs:108-112
        CardPileCmd.AutoPlayFromDrawPile(cs, owner, cards.Count, CardPilePosition.Top, forceExhaust: false, c =>
        {
            if (theDevil.IsUpgraded)
            {
                CardCmd.Upgrade(cs, c);
            }
        });
    }
}

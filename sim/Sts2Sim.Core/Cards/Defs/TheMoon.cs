using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheMoon.cs:46-47,:65-72,:101-106.
// Fills the hand with Shivs; upgraded, the Shivs are upgraded (no OnUpgrade override in the decompile).
[VersionExclusive("0.113.0")]
public sealed class TheMoon : CardDef
{
    public const string CardId = "THE_MOON";
    public const int Cost = 0;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheMoon()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theMoon = play.Card;
        var owner = theMoon.Owner;
        int count = CardPileCmd.MaxCardsInHand - owner.Hand.Cards.Count;
        var shivs = Shiv.CreateInHand(cs, owner, count);
        if (theMoon.IsUpgraded)
        {
            foreach (var current in shivs)
            {
                CardCmd.Upgrade(cs, current);
            }
        }
    }
}

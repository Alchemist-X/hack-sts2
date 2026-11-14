using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheLovers.cs:45-76,:110-113.
// Fills the hand with random cards from the other unlocked character pools (own pool removed when more than one is
// unlocked; CardFactory.GetForCombat on CombatCardGeneration); upgraded, they are upgraded (no OnUpgrade override).
[VersionExclusive("0.113.0")]
public sealed class TheLovers : CardDef
{
    public const string CardId = "THE_LOVERS";
    public const int Cost = 0;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheLovers()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theLovers = play.Card;
        var owner = theLovers.Owner;
        var rs = cs.Run;
        // v0.113.0 Models.Cards/TheLovers.cs:46: UnlockState.CharacterCardPools (Fool pool included when unlocked).
        var pools = rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).ToList();
        if (pools.Count > 1)
        {
            pools.Remove(CardPools.ForCharacter(owner.CharacterId));
        }
        var constraint = CardPools.MultiplayerConstraintFor(rs);
        var cards = pools.SelectMany(c => c.GetUnlockedCards(rs.Unlocks, constraint));
        int count = CardPileCmd.MaxCardsInHand - owner.Hand.Cards.Count;
        var forCombat = CardFactory.GetForCombat(cs, owner, cards, count, rs.Rng.CombatCardGeneration);
        if (theLovers.IsUpgraded)
        {
            foreach (var current in forCombat)
            {
                CardCmd.Upgrade(cs, current);
            }
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, forCombat, PileType.Hand, owner);
    }
}

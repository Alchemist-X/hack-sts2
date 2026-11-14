using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/BlotOutTheSky.cs
// (110 lines), read through decompiled-d009478a Models.Cards/BlotOutTheSky.cs. Cost 1, Skill, Uncommon, Self (:89), Exhaust
// (:86), no vars, upgrade cost -1 (:106-108). OnPlay (:50-54): from the owner's character card pool, unlocked cards
// (`GetUnlockedCards(UnlockState, CardMultiplayerConstraint)`) with the Shoot tag, one distinct card for combat drawn on
// `Rng.CombatCardGeneration` (CardFactory.GetDistinctForCombat); if there is one, it is set free this turn and added to the
// hand as a generated card.
//
// The owner's pool comes from CardPools.ForCharacter (as DISTRACTION does). The FOOL pool joins it in batch I; until then a
// Fool owner throws there and every other character's pool has no Shoot card, so OnPlay generates nothing. The draw itself
// is GenerateFrom, which the tests drive with an explicit option list.
[VersionExclusive("0.113.0")]
public sealed class BlotOutTheSky : CardDef
{
    public const string CardId = "BLOT_OUT_THE_SKY";
    public const int Cost = 1;
    public const int CostUpgrade = -1;
    public const int GeneratedCount = 1;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public BlotOutTheSky()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var owner = CombatStatus.CardOwner(cs, play.Card);
        var rs = cs.Run;
        var pool = CardPools.ForCharacter(owner.CharacterId);
        GenerateFrom(cs, owner, pool.GetUnlockedCards(rs.Unlocks, CardPools.MultiplayerConstraintFor(rs)));
    }

    // :50-54 with the pool's unlocked cards as `options`: Shoot cards only, one distinct card on CombatCardGeneration, free this
    // turn, into the hand.
    public static CardInstance? GenerateFrom(CombatState cs, PlayerState owner, IEnumerable<CardDef> options)
    {
        var shootCards = options.Where(static c => c.CanonicalTags.Contains(CardTag.Shoot));
        var cardModel = CardFactory.GetDistinctForCombat(cs, owner, shootCards, GeneratedCount, cs.Run.Rng.CombatCardGeneration).FirstOrDefault();
        if (cardModel != null)
        {
            cardModel.SetToFreeThisTurn();
            CardPileCmd.AddGeneratedCardToCombat(cs, cardModel, PileType.Hand, owner);
        }
        return cardModel;
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
    }
}

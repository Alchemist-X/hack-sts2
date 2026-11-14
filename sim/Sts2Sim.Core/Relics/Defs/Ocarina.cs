using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0 (Fool relic pool, Uncommon; Fool3Epoch). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/
// Ocarina.cs, whose static melody-tag array is an InitializeArray blob in the flat decompile; the readable body is
// decompiled-d009478a Models.Relics/Ocarina.cs:17-47 and the array is { Wah, Cho, Ki } (GAPS.md section 4, IL blob
// 06 00 00 00 07 00 00 00 08 00 00 00). Rarity Uncommon (:98).
// BeforeHandDraw (:56-63): for the owner on its turn 1 or earlier (PlayerCombatState.TurnNumber <= 1): every card of
// UnlockState.CharacterCardPools (in pool order, GetUnlockedCards with the run's multiplayer constraint) that has any of
// Wah / Cho / Ki; if any, CardFactory.GetDistinctForCombat(owner, list, 1, Rng.CombatCardGeneration), then
// CardPileCmd.AddGeneratedCardsToCombat(cards, Hand, owner). One draw, so the tag order does not matter here.
// Until the FOOL card pool joins UnlockProfile.CharacterCardPoolsFor (batch I) the five ported pools hold no melody card and
// the relic does nothing; GenerateFrom takes the pools' unlocked cards so that tests can pass Fool cards directly (a CardPool
// resolves its ids through the card catalog, which has no Fool rows before batch I).
[VersionExclusive("0.113.0")]
public sealed class Ocarina : RelicModel
{
    public const string RelicId = "OCARINA";

    // Ocarina.cs _melodyTags (GAPS.md section 4)
    public static readonly IReadOnlyList<CardTag> MelodyTags = Array.AsReadOnly(new[] { CardTag.Wah, CardTag.Cho, CardTag.Ki });

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Uncommon;

    public override void BeforeHandDraw(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner) || Owner.TurnNumber > 1)
        {
            return;
        }
        GenerateFrom(cs, UnlockedCharacterCards(cs.Run));
    }

    /// <summary>The body of BeforeHandDraw after the owner / turn check (Ocarina.cs:58-63), over the unlocked cards of the
    /// character pools in pool order.</summary>
    public IReadOnlyList<CardInstance> GenerateFrom(CombatState cs, IEnumerable<CardDef> characterPoolCards)
    {
        var list = MelodyCards(characterPoolCards);
        if (list.Count == 0)
        {
            return Array.Empty<CardInstance>();
        }
        var cards = CardFactory.GetDistinctForCombat(cs, Owner, list, 1, cs.Run.Rng.CombatCardGeneration).ToList();
        CardPileCmd.AddGeneratedCardsToCombat(cs, cards, PileType.Hand, Owner);
        return cards;
    }

    /// <summary>Ocarina.cs:58 / BottledSong.cs:85-89: UnlockState.CharacterCardPools.SelectMany(p =>
    /// p.GetUnlockedCards(UnlockState, RunState.CardMultiplayerConstraint)), in pool order.</summary>
    public static List<CardDef> UnlockedCharacterCards(RunState rs)
    {
        var constraint = CardPools.MultiplayerConstraintFor(rs);
        return rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).SelectMany(p => p.GetUnlockedCards(rs.Unlocks, constraint)).ToList();
    }

    /// <summary>Ocarina.cs:58 (BottledSong.cs:89 is the same filter): the cards that carry any melody tag, order kept. The
    /// game reads CardModel.Tags; the sim's tags are CardDef.CanonicalTags.</summary>
    public static List<CardDef> MelodyCards(IEnumerable<CardDef> cards)
        => cards.Where(c => c.CanonicalTags.Any(MelodyTags.Contains)).ToList();
}

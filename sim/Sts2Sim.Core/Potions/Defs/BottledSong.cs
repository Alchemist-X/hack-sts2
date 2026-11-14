using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Potions;

// NEW in v0.113.0 (Fool potion pool, Uncommon; Fool4Epoch). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Potions/
// BottledSong.cs (:85-102; its local melody-tag array is an InitializeArray blob in the flat decompile). Readable body:
// decompiled-d009478a Models.Potions/BottledSong.cs:22-48; the array is { Wah, Cho, Ki } in that order (GAPS.md section 4).
// Uncommon, CombatOnly, TargetType AnyPlayer (:136-140).
// OnUse: AssertValidForTargetedPotion; targetPlayer = target.Player; the melody cards of targetPlayer's
// UnlockState.CharacterCardPools (GetUnlockedCards with the run's multiplayer constraint); then for Wah, then Cho, then Ki:
// GetDistinctForCombat(targetPlayer, cards with that tag, 1, Rng.CombatCardGeneration).FirstOrDefault(); a non-null card is
// SetToFreeThisTurn and kept. Finally one AddGeneratedCardsToCombat(list, Hand, potion Owner) (:102): the cards are generated
// for the target but go to the potion owner's hand (the same player in single player). The three draws are independent
// calls, so a two-tag card (e.g. CHO_KI) can come twice. Until the FOOL pool joins CharacterCardPoolsFor (batch I) the five
// ported pools hold no melody card and the potion adds nothing; GenerateFrom takes the pools' unlocked cards for tests.
[VersionExclusive("0.113.0")]
public sealed class BottledSong : PotionModel
{
    public const string PotionId = "BOTTLED_SONG";

    // BottledSong.cs melodyTags (GAPS.md section 4: Wah, Cho, Ki)
    public static readonly IReadOnlyList<CardTag> MelodyTags = Array.AsReadOnly(new[] { CardTag.Wah, CardTag.Cho, CardTag.Ki });

    public override string Id => PotionId;

    public override PotionRarity Rarity => PotionRarity.Uncommon;

    public override PotionUsage Usage => PotionUsage.CombatOnly;

    public override TargetType TargetType => TargetType.AnyPlayer;

    protected override void OnUse(RunState rs, CreatureState? target)
    {
        AssertValidForTargetedPotion(target);
        var cs = RequireCombat(rs);
        var targetPlayer = (PlayerState)target;
        GenerateFrom(cs, targetPlayer, Ocarina.UnlockedCharacterCards(rs));
    }

    /// <summary>OnUse after the target check (BottledSong.cs:85-102), over the unlocked cards of the target's character
    /// pools in pool order (single player: the run's unlock state).</summary>
    public IReadOnlyList<CardInstance> GenerateFrom(CombatState cs, PlayerState targetPlayer, IEnumerable<CardDef> characterPoolCards)
    {
        var rs = cs.Run;
        var source = Ocarina.MelodyCards(characterPoolCards);
        var list = new List<CardInstance>();
        foreach (var melodyTag in MelodyTags)
        {
            var card = CardFactory.GetDistinctForCombat(cs, targetPlayer, source.Where(c => c.CanonicalTags.Contains(melodyTag)), 1, rs.Rng.CombatCardGeneration).FirstOrDefault();
            if (card != null)
            {
                card.SetToFreeThisTurn();
                list.Add(card);
            }
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, list, PileType.Hand, Owner);
        return list;
    }
}

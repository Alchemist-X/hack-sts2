namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C5; source: KI_VERSE). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/KiVersePower.cs
// (194 lines), read through decompiled-d009478a Models.Powers/KiVersePower.cs. Buff, Counter (:151-153). Like BURST_POWER for
// melody cards: ModifyCardPlayCount (:155-166) adds one play to each of the owner's cards with a Wah, Cho or Ki tag;
// AfterModifyingCardPlayCount (:169, body :21-60) decrements by 1 (PowerCmd.Decrement, :48), so each stack replays one melody
// card. Removed outright at the end of a side turn in which the owner took part (AfterSideTurnEnd, :182, body :84-130, :119).
// The game reads card.Tags (= CanonicalTags, or KI_WHIP's Tags override); the sim reads CanonicalTags, where KI_WHIP keeps Ki.
// No state beyond Amount: nothing to clone or hash.
[VersionExclusive("0.113.0")]
public sealed class KiVersePower : PowerModel
{
    public const string PowerId = "KI_VERSE_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override int ModifyCardPlayCount(CombatState cs, CardInstance card, CreatureState? target, int playCount)
    {
        if (!ReferenceEquals(CombatStatus.CardOwnerCreature(cs, card), Owner))
        {
            return playCount;
        }
        var tags = card.Def.CanonicalTags;
        if (!tags.Contains(CardTag.Wah) && !tags.Contains(CardTag.Cho) && !tags.Contains(CardTag.Ki))
        {
            return playCount;
        }
        return playCount + 1;
    }

    public override void AfterModifyingCardPlayCount(CombatState cs, CardInstance card)
    {
        PowerCmd.Decrement(cs, this);
    }

    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (CombatStatus.ContainsById(participants, Owner))
        {
            PowerCmd.Remove(cs, this);
        }
    }
}

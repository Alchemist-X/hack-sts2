using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: SONG_PATH). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// SongPathPower.cs (read through decompiled-d009478a Models.Powers/SongPathPower.cs). Buff, Counter (:89-91).
// AfterCardPlayed (:54-57): an own card with the Cho tag whose play is the first STARTED Cho play this turn
// (MelodyCmd.IsFirstPlayThisTurn; a replay never is) -> the owner gains Amount block, Unpowered, no card play.
[VersionExclusive("0.113.0")]
public sealed class SongPathPower : PowerModel
{
    public const string PowerId = "SONG_PATH_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        var card = cardPlay.Card;
        if (Owner is not PlayerState player || !ReferenceEquals(CombatStatus.CardOwner(cs, card), player))
        {
            return;
        }
        if (!card.Def.CanonicalTags.Contains(CardTag.Cho) || !MelodyCmd.IsFirstPlayThisTurn(cs, cardPlay, CardTag.Cho))
        {
            return;
        }
        CreatureCmd.GainBlock(cs, Owner, Amount, ValueProp.Unpowered, null);
    }
}

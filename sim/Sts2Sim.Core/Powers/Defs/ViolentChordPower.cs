using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: VIOLENT_CHORD). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// ViolentChordPower.cs (read through decompiled-d009478a Models.Powers/ViolentChordPower.cs). Buff, Counter (:94-96).
// AfterCardPlayed (:57-60): an own card with the Wah tag whose play is the first STARTED Wah play this turn ->
// CreatureCmd.Damage(CombatState.HittableEnemies, Amount, Unpowered, dealer Owner) (no card source).
[VersionExclusive("0.113.0")]
public sealed class ViolentChordPower : PowerModel
{
    public const string PowerId = "VIOLENT_CHORD_POWER";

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
        if (!card.Def.CanonicalTags.Contains(CardTag.Wah) || !MelodyCmd.IsFirstPlayThisTurn(cs, cardPlay, CardTag.Wah))
        {
            return;
        }
        var hittable = new List<MonsterState>();
        cs.GetHittableEnemies(hittable);
        CreatureCmd.Damage(cs, hittable, Amount, ValueProp.Unpowered, Owner);
    }
}

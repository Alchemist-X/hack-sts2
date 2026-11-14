using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C7; source ECSTASY). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/EcstasyPower.cs: Buff (:118), Counter (:120).
// AfterPlayerTurnStart (:129, state machine :59-85): for the owner's turn only, the SADNESS cards in the owner's hand (hand
// order) are StableShuffled on CombatCardSelection, the first Amount of them are taken, a new JOY is created for each (in
// that order) and all are transformed in one batched CardCmd.Transform (rng null). No Sadness: nothing, no RNG draw.
[VersionExclusive("0.113.0")]
public sealed class EcstasyPower : PowerModel
{
    public const string PowerId = "ECSTASY_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // EcstasyPower.cs:59-85
    public override void AfterPlayerTurnStart(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner as PlayerState))
        {
            return;
        }
        var owner = (PlayerState)Owner;
        var sadness = owner.Hand.Cards.Where(c => c.Id == Sadness.CardId).ToList();
        if (sadness.Count == 0)
        {
            return;
        }
        sadness.StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs));
        var taken = sadness.Take(Amount).ToList();
        var transformations = new List<CardTransformation>(taken.Count);
        foreach (var item in taken)
        {
            var replacement = cs.CreateCard(Joy.CardId, owner);
            transformations.Add(new CardTransformation(cs, item, replacement));
        }
        CardCmd.Transform(cs, transformations, null);
    }
}

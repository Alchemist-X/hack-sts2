using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/SimpletonPower.cs. Counter buff: when its owner enters the auto post-play phase, Amount times,
// auto-play a card drawn from the cheapest playable cards in hand. Like STAMPEDE_POWER (same loop), but the candidates are every
// non-Unplayable card grouped by resolved cost (X-cost cards sort last at 999999999), the lowest-cost group is picked
// (OrderBy over GroupBy: groups in first-appearance order, cards in hand order), and the card is a CombatCardSelection pick.
[VersionExclusive("0.113.0")]
public sealed class SimpletonPower : PowerModel
{
    public const string PowerId = "SIMPLETON_POWER";

    private const int XCostSortKey = 999999999;

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // Models.Powers/SimpletonPower.cs AfterAutoPostPlayPhaseEntered (state machine IL_0170 loop)
    public override void AfterAutoPostPlayPhaseEntered(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner as PlayerState))
        {
            return;
        }
        var hand = player.Hand;
        for (int i = 0; i < Amount; i++)
        {
            var cheapest = hand.Cards
                .Where(c => !c.HasKeywordInCombat(cs, CardKeyword.Unplayable))
                .GroupBy(c => !c.EnergyCost.CostsX ? c.EnergyCost.GetResolved(cs, c) : XCostSortKey)
                .OrderBy(g => g.Key)
                .FirstOrDefault();
            if (cheapest == null)
            {
                continue;
            }
            var cardModel = cs.Rng.CombatCardSelection.NextItem((IReadOnlyList<CardInstance>)cheapest.ToList());
            if (cardModel != null)
            {
                CardCmd.AutoPlay(cs, cardModel, null);
            }
        }
    }
}

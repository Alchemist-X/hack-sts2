namespace Sts2Sim.Core.Powers;

public sealed class DrawCardsNextTurnPower : PowerModel
{
    public const string PowerId = "DRAW_CARDS_NEXT_TURN_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override decimal ModifyHandDraw(CombatState cs, PlayerState player, decimal count)
    {
        if (!ReferenceEquals(player, Owner as PlayerState))
        {
            return count;
        }
        if (AmountOnTurnStart == 0)
        {
            return count;
        }
        return count + Amount;
    }

    // v0.113.0: Models.Powers/DrawCardsNextTurnPower.cs:94 (state machine :40-50). The power now removes itself after it
    // modified the hand draw (Hook.AfterModifyingHandDraw only reaches the models that changed the count), replacing the
    // v0.111.0 AfterSideTurnStart removal.
    public override void AfterModifyingHandDraw(CombatState cs)
    {
        PowerCmd.Remove(cs, this);
    }
}

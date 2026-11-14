namespace Sts2Sim.Core.Powers;

// v0.113.0: replaces AMBERGRIS_POWER as the power Ambergris applies (Models.Powers/ExtraTurnPower.cs:12). Same rule as
// AmbergrisPower; the only difference is that the game now draws it (IsVisibleInternal => true, ExtraTurnPower.cs:87).
public sealed class ExtraTurnPower : PowerModel
{
    public const string PowerId = "EXTRA_TURN_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    protected override bool IsVisibleInternal => true;

    // Models.Powers/ExtraTurnPower.cs:89
    public override bool ShouldTakeExtraTurn(CombatState cs, PlayerState player)
    {
        if (Amount > 0)
        {
            return ReferenceEquals(player, Owner as PlayerState);
        }
        return false;
    }

    // Models.Powers/ExtraTurnPower.cs:99 (state machine :49-51)
    public override void AfterTakingExtraTurn(CombatState cs, PlayerState player)
    {
        if (ReferenceEquals(player, Owner as PlayerState))
        {
            PowerCmd.Decrement(cs, this);
        }
    }
}

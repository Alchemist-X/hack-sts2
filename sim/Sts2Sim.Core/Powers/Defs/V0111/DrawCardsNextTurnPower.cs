namespace Sts2Sim.Core.Powers;

// FROZEN COPY (v0.111.0 rules) of Powers/Defs/DrawCardsNextTurnPower.cs as of commit 06a2c25 (pre-migration), class renamed.
// v0.111.0 Models.Powers/DrawCardsNextTurnPower.cs:105 (state machine :20-60): the power removes itself in AfterSideTurnStart
// once its owner's turn started with a non-zero amount. The current class is the v0.113.0 version, which removes itself in
// AfterModifyingHandDraw instead (a different hook set, hence a copy).
[RulesUntil(GameVersions.V0111)]
public sealed class DrawCardsNextTurnPowerV0111 : PowerModel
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

    public override void AfterSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (CombatStatus.ContainsById(participants, Owner) && AmountOnTurnStart != 0)
        {
            PowerCmd.Remove(cs, this);
        }
    }
}

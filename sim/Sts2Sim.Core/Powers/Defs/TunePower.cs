using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: TUNE). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// TunePower.cs (read through decompiled-d009478a Models.Powers/TunePower.cs). Buff, Counter (:90-92).
// AfterSideTurnEnd (:55-58): when a side other than the enemy side ends its turn and the owner played a Ki card this turn
// (a finished play), apply FREE_CARD_POWER Amount to the owner (applier the owner, no card source). The check is on the side
// only, not on whether the owner took part (game text).
[VersionExclusive("0.113.0")]
public sealed class TunePower : PowerModel
{
    public const string PowerId = "TUNE_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (side == CombatSide.Enemy || Owner is not PlayerState player || !MelodyCmd.PlayedKiThisTurn(cs, player))
        {
            return;
        }
        PowerCmd.Apply<FreeCardPower>(cs, Owner, Amount, Owner, null);
    }
}

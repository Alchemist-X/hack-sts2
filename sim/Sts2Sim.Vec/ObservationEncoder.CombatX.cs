using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.State;

namespace Sts2Sim.Vec;

// Inputs v3 combat_x (owner X; sim/VEC.md "Inputs v3 fields"): what ending the turn now costs, from the Core's
// read-only EndTurnPreview. Zero row (ClearObservation) unless it is the player's side of a live combat.
public static partial class ObservationEncoder
{
    static partial void EncodeCombatX(CombatState cs, ReadOnlySpan<int> gi, Span<int> combatX)
    {
        if (!EndTurnPreview.TryCompute(cs, gi[GI.IncomingDamage], out var r))
        {
            return;
        }
        combatX[CxCol.Valid] = 1;
        combatX[CxCol.EotBlockable] = r.EotBlockable;
        combatX[CxCol.EotUnblockable] = r.EotUnblockable;
        combatX[CxCol.TurnStartHpLoss] = r.TurnStartHpLoss;
        combatX[CxCol.HpAfterEot] = r.HpAfterEot;
        combatX[CxCol.HpAfterEnemyTurn] = r.HpAfterEnemyTurn;
        combatX[CxCol.EotSourcesN] = r.SourcesN;
    }
}

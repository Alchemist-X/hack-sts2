using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/HiddenRootsPower.cs. Counter buff (Fool content): at the start of each turn of its owner's
// side, STRETCH_POWER of Amount (applier owner).
[VersionExclusive("0.113.0")]
public sealed class HiddenRootsPower : PowerModel
{
    public const string PowerId = "HIDDEN_ROOTS_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // Models.Powers/HiddenRootsPower.cs AfterSideTurnStart (state machine: participants contain owner -> Apply Stretch)
    public override void AfterSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        using (cs.Choice.PushContext(ChoiceContextKind.Throwing))
        {
            PowerCmd.Apply<StretchPower>(cs, Owner, Amount, Owner, null);
        }
    }
}

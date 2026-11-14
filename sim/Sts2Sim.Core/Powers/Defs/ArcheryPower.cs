namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/ArcheryPower.cs (108 lines),
// read through decompiled-d009478a Models.Powers/ArcheryPower.cs. Buff, Counter (:91). AfterSideTurnStart (:96, state machine
// :54-57): when the owner is among the side's participants, AIM_POWER Amount on the owner, applier = the owner, no card source.
// Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class ArcheryPower : PowerModel
{
    public const string PowerId = "ARCHERY_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void AfterSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        PowerCmd.Apply<AimPower>(cs, Owner, Amount, Owner, null);
    }
}

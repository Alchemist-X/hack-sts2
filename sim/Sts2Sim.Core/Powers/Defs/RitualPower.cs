namespace Sts2Sim.Core.Powers;

public sealed class RitualPower : PowerModel
{
    public const string PowerId = "RITUAL_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public bool WasJustAppliedByEnemy { get; private set; }

    public override void AfterApplied(CombatState cs, CreatureState? applier, CardInstance? cardSource)
    {
        // v0.113.0: Models.Powers/RitualPower.cs:118-124 also requires the enemy side's turn.
        // v0.111.0 (RitualPower.cs:116-123 of the v0.111.0 decompile): Owner.IsEnemy only.
        if (Owner.IsEnemy && (!cs.IsV0113 || (CombatStatus.CombatOf(cs, Owner) != null && cs.CurrentSide == CombatSide.Enemy)))
        {
            WasJustAppliedByEnemy = true;
        }
    }

    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        if (!WasJustAppliedByEnemy)
        {
            PowerCmd.Apply<StrengthPower>(cs, Owner, Amount, Owner, null);
        }
        WasJustAppliedByEnemy = false;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(WasJustAppliedByEnemy);
    }
}

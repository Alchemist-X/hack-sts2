using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/LagavulinMatriarchDominionPower.cs. Single debuff from the LAGAVULIN_MATRIARCH dominion
// monster (batch 4). At the end of the player side's turn, if its owner took part: Strength -Amount, then Dexterity -Amount
// (applier null), then the power removes itself.
[VersionExclusive("0.113.0")]
public sealed class LagavulinMatriarchDominionPower : PowerModel
{
    public const string PowerId = "LAGAVULIN_MATRIARCH_DOMINION_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Debuff;

    public override PowerStackType StackType => PowerStackType.Single;

    // Models.Powers/LagavulinMatriarchDominionPower.cs AfterSideTurnEnd (state machine: Strength -> Dexterity -> Remove)
    public override void AfterSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (side != CombatSide.Player || !CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        using (cs.Choice.PushContext(ChoiceContextKind.Throwing))
        {
            PowerCmd.Apply<StrengthPower>(cs, Owner, -Amount, null, null);
            PowerCmd.Apply<DexterityPower>(cs, Owner, -Amount, null, null);
        }
        PowerCmd.Remove(cs, this);
    }
}

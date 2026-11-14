using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/ExerciseMat.cs. Fool pool, Common. Applies STRETCH_POWER (version-exclusive), so this is too.
[VersionExclusive("0.113.0")]
public sealed class ExerciseMat : RelicModel
{
    public const string RelicId = "EXERCISE_MAT";

    public override string Id => RelicId;

    // Models.Relics/ExerciseMat.cs:91
    public override RelicRarity Rarity => RelicRarity.Common;

    // Models.Relics/ExerciseMat.cs:93
    protected override IEnumerable<DynamicVar> CanonicalVars => new[]
    {
        new PowerVar<StretchPower>(6m)
    };

    // Models.Relics/ExerciseMat.cs AfterSideTurnStart (state machine :56-58): owner's turn <= 1 -> Stretch 6, applier owner
    public override void AfterSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!participants.Any(p => ReferenceEquals(p, Owner)) || Owner.TurnNumber > 1)
        {
            return;
        }
        PowerCmd.Apply<StretchPower>(cs, Owner, DynamicVars["StretchPower"].IntValue, Owner, null);
    }
}

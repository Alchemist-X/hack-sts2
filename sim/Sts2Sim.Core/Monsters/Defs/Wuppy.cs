namespace Sts2Sim.Core.Monsters;

// NEW in v0.113.0: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Monsters/Wuppy.cs. The pet of the Wuppy relic
// (WuppyInTrouble event): 50 HP (the relic sets the creature's max HP), interactable, one NOTHING_MOVE state.
[VersionExclusive("0.113.0")]
public sealed class Wuppy : MonsterDef
{
    public const string MonsterIdEntry = "WUPPY";
    public const string NothingMoveId = "NOTHING_MOVE";
    public const int InitialHp = 50;

    public Wuppy()
        : base(MonsterIdEntry)
    {
    }

    public override int MinInitialHp(CombatState cs) => InitialHp;

    public override int MaxInitialHp(CombatState cs) => InitialHp;

    public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
    {
        var nothing = new MoveStateDef(NothingMoveId, NothingMove);
        nothing.FollowUpState = nothing;
        return new MonsterMoveStateMachineDef(new AiStateDef[] { nothing }, nothing);
    }

    private static void NothingMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
    }
}

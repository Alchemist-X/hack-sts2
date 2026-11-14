namespace Sts2Sim.Core.Monsters;

// NEW in v0.113.0: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Monsters/ByrdineMonster.cs. The pet of the Byrdine
// relic: 9999 HP, not interactable, one NOTHING_MOVE state (as Byrdpip). Skins (hair, character) are presentation only.
[VersionExclusive("0.113.0")]
public sealed class ByrdineMonster : MonsterDef
{
    public const string MonsterIdEntry = "BYRDINE_MONSTER";
    public const string NothingMoveId = "NOTHING_MOVE";
    public const int InitialHp = 9999;

    public ByrdineMonster()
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

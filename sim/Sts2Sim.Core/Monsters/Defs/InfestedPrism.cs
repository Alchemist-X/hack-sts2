namespace Sts2Sim.Core.Monsters;

public sealed class InfestedPrism : MonsterDef
{
    public const string MonsterIdEntry = "INFESTED_PRISM";
    public const string JabMoveId = "JAB_MOVE";
    public const string Jab2MoveId = "JAB_MOVE_2";
    public const string WhirlwindMoveId = "WHIRLWIND_MOVE";
    public const string PulsateMoveId = "PULSATE_MOVE";

    public const int HpBase = 161;
    public const int HpTough = 171;
    public const int JabDamageBase = 15;
    public const int JabDamageDeadly = 17;
    public const int VitalSparkAmountBase = 2;
    public const int VitalSparkAmountDeadly = 3;
    public const int PulsateDamageBase = 8;
    public const int PulsateDamageDeadly = 10;
    public const int WhirlwindDamageBase = 5;
    public const int WhirlwindDamageDeadly = 6;
    public const int WhirlwindRepeat = 3;

    // v0.111.0 (output/server-bootstrap/linux-decompiled/MegaCrit.Sts2.Core.Models.Monsters/InfestedPrism.cs:488-492, :516-523):
    // the second slot was RADIATE_MOVE (attack 11/13 + block 11/13) and PULSATE gained block 20/22 instead of applying Vulnerable.
    public const string RadiateMoveIdV0111 = "RADIATE_MOVE";
    public const int PulsateBlockBaseV0111 = 20;
    public const int PulsateBlockToughV0111 = 22;
    public const int RadiateDamageBaseV0111 = 11;
    public const int RadiateDamageDeadlyV0111 = 13;
    public const int RadiateBlockBaseV0111 = 11;
    public const int RadiateBlockDeadlyV0111 = 13;

    public InfestedPrism()
        : base(MonsterIdEntry)
    {
    }

    public override int MinInitialHp(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.ToughEnemies, HpTough, HpBase);

    public override int MaxInitialHp(CombatState cs) => MinInitialHp(cs);

    public static int JabDamage(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, JabDamageDeadly, JabDamageBase);

    public static int VitalSparkAmount(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, VitalSparkAmountDeadly, VitalSparkAmountBase);

    public static int PulsateDamage(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, PulsateDamageDeadly, PulsateDamageBase);

    public static int WhirlwindDamage(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, WhirlwindDamageDeadly, WhirlwindDamageBase);

    public static int PulsateBlockV0111(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.ToughEnemies, PulsateBlockToughV0111, PulsateBlockBaseV0111);

    public static int RadiateDamageV0111(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, RadiateDamageDeadlyV0111, RadiateDamageBaseV0111);

    public static int RadiateBlockV0111(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, RadiateBlockDeadlyV0111, RadiateBlockBaseV0111);

    public override void AfterAddedToRoom(CombatState cs, MonsterState self)
    {
        PowerCmd.Apply<VitalSparkPower>(cs, self, VitalSparkAmount(cs), self, null);
    }

    // v0.113.0 InfestedPrism.cs:415-429: RADIATE_MOVE removed; second slot is JAB_MOVE_2 (same Jab); PULSATE now
    // attacks, applies 1 Vulnerable to the targets and gains Vital Spark (no block), intents Attack+Debuff+Buff.
    public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
    {
        if (!cs.IsV0113)
        {
            return GenerateMoveStateMachineV0111(cs);
        }
        var jab = new MoveStateDef(JabMoveId, JabMove, new SingleAttackIntent(JabDamage(cs)));
        var jab2 = new MoveStateDef(Jab2MoveId, JabMove, new SingleAttackIntent(JabDamage(cs)));
        var whirlwind = new MoveStateDef(WhirlwindMoveId, WhirlwindMove, new MultiAttackIntent(WhirlwindDamage(cs), WhirlwindRepeat));
        var pulsate = new MoveStateDef(PulsateMoveId, PulsateMove, new SingleAttackIntent(PulsateDamage(cs)), new DebuffIntent(), Intents.Buff);
        jab.FollowUpState = jab2;
        jab2.FollowUpState = whirlwind;
        whirlwind.FollowUpState = pulsate;
        pulsate.FollowUpState = jab;
        return new MonsterMoveStateMachineDef(new AiStateDef[] { jab, jab2, whirlwind, pulsate }, jab);
    }

    private static void JabMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, JabDamage(cs)).FromMonster(self).Execute();
    }

    private static void WhirlwindMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, WhirlwindDamage(cs)).WithHitCount(WhirlwindRepeat).FromMonster(self).Execute();
    }

    private static void PulsateMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, PulsateDamage(cs)).FromMonster(self).Execute();
        PowerCmd.Apply<VulnerablePower>(cs, targets, 1m, self, null);
        PowerCmd.Apply<VitalSparkPower>(cs, self, VitalSparkAmount(cs), self, null);
    }

    // ---- v0.111.0 rules (the 06a2c25 port, verbatim apart from the V0111 names) ----

    private static MonsterMoveStateMachineDef GenerateMoveStateMachineV0111(CombatState cs)
    {
        var jab = new MoveStateDef(JabMoveId, JabMove, new SingleAttackIntent(JabDamage(cs)));
        var radiate = new MoveStateDef(RadiateMoveIdV0111, RadiateMoveV0111, new SingleAttackIntent(RadiateDamageV0111(cs)), Intents.Defend);
        var whirlwind = new MoveStateDef(WhirlwindMoveId, WhirlwindMove, new MultiAttackIntent(WhirlwindDamage(cs), WhirlwindRepeat));
        var pulsate = new MoveStateDef(PulsateMoveId, PulsateMoveV0111, new SingleAttackIntent(PulsateDamage(cs)), Intents.Buff, Intents.Defend);
        jab.FollowUpState = radiate;
        radiate.FollowUpState = whirlwind;
        whirlwind.FollowUpState = pulsate;
        pulsate.FollowUpState = jab;
        return new MonsterMoveStateMachineDef(new AiStateDef[] { jab, radiate, whirlwind, pulsate }, jab);
    }

    private static void RadiateMoveV0111(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, RadiateDamageV0111(cs)).FromMonster(self).Execute();
        CreatureCmd.GainBlock(cs, self, RadiateBlockV0111(cs), ValueProp.Move, null);
    }

    private static void PulsateMoveV0111(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, PulsateDamage(cs)).FromMonster(self).Execute();
        CreatureCmd.GainBlock(cs, self, PulsateBlockV0111(cs), ValueProp.Move, null);
        PowerCmd.Apply<VitalSparkPower>(cs, self, VitalSparkAmount(cs), self, null);
    }
}

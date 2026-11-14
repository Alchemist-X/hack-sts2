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

    public override void AfterAddedToRoom(CombatState cs, MonsterState self)
    {
        PowerCmd.Apply<VitalSparkPower>(cs, self, VitalSparkAmount(cs), self, null);
    }

    // v0.113.0 InfestedPrism.cs:415-429: RADIATE_MOVE removed; second slot is JAB_MOVE_2 (same Jab); PULSATE now
    // attacks, applies 1 Vulnerable to the targets and gains Vital Spark (no block), intents Attack+Debuff+Buff.
    public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
    {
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
}

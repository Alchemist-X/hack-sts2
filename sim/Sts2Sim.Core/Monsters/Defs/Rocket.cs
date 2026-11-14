namespace Sts2Sim.Core.Monsters;

// v0.113.0 (Models.Monsters/Rocket.cs:679-724): moves renamed TARGETING_RETICLE -> CALCULATING, PRECISION_BEAM ->
// PRECISE_SMASH, LASER -> ROCKET_CLAW with unchanged numbers and cycle; a sixth state PRECISE_SMASH_MOVE_2 is
// registered but no state leads to it. Dread-only additions (Plating 14 on spawn, ROCKET_CLAW +5) are not reachable
// in the sim (no Dread game mode): AscensionHelper.IsDread() is false.
public sealed class Rocket : MonsterDef
{
    public const string MonsterIdEntry = "ROCKET";
    public const string CalculatingMoveId = "CALCULATING_MOVE";
    public const string PreciseSmashMoveId = "PRECISE_SMASH_MOVE";
    public const string PreciseSmash2MoveId = "PRECISE_SMASH_MOVE_2";
    public const string ChargeUpMoveId = "CHARGE_UP_MOVE";
    public const string RocketClawMoveId = "ROCKET_CLAW_MOVE";
    public const string RechargeMoveId = "RECHARGE_MOVE";

    // v0.111.0 move ids (output/server-bootstrap/linux-decompiled/MegaCrit.Sts2.Core.Models.Monsters/Rocket.cs:662-671): same numbers,
    // same five-state cycle, no PRECISE_SMASH_MOVE_2 state. Move ids are canonical (the AI writes them).
    public const string TargetingReticleMoveIdV0111 = "TARGETING_RETICLE_MOVE";
    public const string PrecisionBeamMoveIdV0111 = "PRECISION_BEAM_MOVE";
    public const string LaserMoveIdV0111 = "LASER_MOVE";

    public const int InitialHpBase = 199;
    public const int InitialHpTough = 209;
    public const int CalculatingDamageBase = 3;
    public const int CalculatingDamageDeadly = 4;
    public const int PreciseSmashDamageBase = 18;
    public const int PreciseSmashDamageDeadly = 20;
    public const int RocketClawDamageBase = 31;
    public const int RocketClawDamageDeadly = 35;
    public const int ChargeUpStrengthBase = 2;
    public const int ChargeUpStrengthDeadly = 3;

    public Rocket()
        : base(MonsterIdEntry)
    {
    }

    public override int MinInitialHp(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.ToughEnemies, InitialHpTough, InitialHpBase);

    public override int MaxInitialHp(CombatState cs) => MinInitialHp(cs);

    public static int CalculatingDamage(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, CalculatingDamageDeadly, CalculatingDamageBase);

    public static int PreciseSmashDamage(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, PreciseSmashDamageDeadly, PreciseSmashDamageBase);

    public static int RocketClawDamage(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, RocketClawDamageDeadly, RocketClawDamageBase);

    public static int ChargeUpStrengthGain(CombatState cs) => cs.GetValueIfAscension(AscensionLevel.DeadlyEnemies, ChargeUpStrengthDeadly, ChargeUpStrengthBase);

    public override void AfterAddedToRoom(CombatState cs, MonsterState self)
    {
        PowerCmd.Apply<SurroundedPower>(cs, cs.GetOpponentsOf(self), 1m, self, null);
        PowerCmd.Apply<BackAttackRightPower>(cs, self, 1m, self, null);
        PowerCmd.Apply<CrabRagePower>(cs, self, 1m, self, null);
        // Rocket.cs:172-174: Plating only when PlatingAmount > 0 (Dread only) - never in the sim.
    }

    public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
    {
        if (!cs.IsV0113)
        {
            return GenerateMoveStateMachineV0111(cs);
        }
        var calculating = new MoveStateDef(CalculatingMoveId, CalculatingMove, new SingleAttackIntent(CalculatingDamage(cs)));
        var preciseSmash = new MoveStateDef(PreciseSmashMoveId, PreciseSmashMove, new SingleAttackIntent(PreciseSmashDamage(cs)));
        var preciseSmash2 = new MoveStateDef(PreciseSmash2MoveId, PreciseSmashMove, new SingleAttackIntent(PreciseSmashDamage(cs)));
        var chargeUp = new MoveStateDef(ChargeUpMoveId, ChargeUpMove, Intents.Buff);
        var rocketClaw = new MoveStateDef(RocketClawMoveId, RocketClawMove, new SingleAttackIntent(RocketClawDamage(cs)));
        var recharge = new MoveStateDef(RechargeMoveId, RechargeMove, Intents.Sleep);
        calculating.FollowUpState = preciseSmash;
        preciseSmash.FollowUpState = chargeUp;
        chargeUp.FollowUpState = rocketClaw;
        rocketClaw.FollowUpState = recharge;
        recharge.FollowUpState = calculating;
        return new MonsterMoveStateMachineDef(new AiStateDef[] { calculating, preciseSmash, preciseSmash2, chargeUp, rocketClaw, recharge }, calculating);
    }

    private static void CalculatingMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, CalculatingDamage(cs)).FromMonster(self).Execute();
    }

    private static void PreciseSmashMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, PreciseSmashDamage(cs)).FromMonster(self).Execute();
    }

    private static void ChargeUpMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        PowerCmd.Apply<StrengthPower>(cs, self, ChargeUpStrengthGain(cs), self, null);
    }

    private static void RocketClawMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
        DamageCmd.Attack(cs, RocketClawDamage(cs)).FromMonster(self).Execute();
    }

    private static void RechargeMove(CombatState cs, MonsterState self, IReadOnlyList<CreatureState> targets)
    {
    }

    // v0.111.0 rules: the 06a2c25 state machine (the moves' bodies are unchanged, only the ids and the extra state differ).
    private static MonsterMoveStateMachineDef GenerateMoveStateMachineV0111(CombatState cs)
    {
        var targetingReticle = new MoveStateDef(TargetingReticleMoveIdV0111, CalculatingMove, new SingleAttackIntent(CalculatingDamage(cs)));
        var precisionBeam = new MoveStateDef(PrecisionBeamMoveIdV0111, PreciseSmashMove, new SingleAttackIntent(PreciseSmashDamage(cs)));
        var chargeUp = new MoveStateDef(ChargeUpMoveId, ChargeUpMove, Intents.Buff);
        var laser = new MoveStateDef(LaserMoveIdV0111, RocketClawMove, new SingleAttackIntent(RocketClawDamage(cs)));
        var recharge = new MoveStateDef(RechargeMoveId, RechargeMove, Intents.Sleep);
        targetingReticle.FollowUpState = precisionBeam;
        precisionBeam.FollowUpState = chargeUp;
        chargeUp.FollowUpState = laser;
        laser.FollowUpState = recharge;
        recharge.FollowUpState = targetingReticle;
        return new MonsterMoveStateMachineDef(new AiStateDef[] { targetingReticle, precisionBeam, chargeUp, laser, recharge }, targetingReticle);
    }
}

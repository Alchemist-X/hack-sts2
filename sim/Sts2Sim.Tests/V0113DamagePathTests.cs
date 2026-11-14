using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.113.0 CreatureCmd.Damage path changes (audit items CMD-01 = HOOK-02 = MODEL-03, CMD-02, CMD-03): the pre-block damage
/// target hook (Commands/CreatureCmd.cs:3992-4004, Hooks/Hook.cs:11533-11550), the ModifyDamageHookType overload used by
/// Omnislice's splash (Models.Cards/Omnislice.cs:142), ThornsPower's version-gated Omnislice clause, and LoseMaxHp's card source
/// (Commands/CreatureCmd.cs:4392, Models.Cards/BrightestFlame.cs:94). Default tests run the v0.113.0 rules; [RulesVersion("0.111.0")]
/// keeps the old ones.
/// </summary>
public static class V0113DamagePathTests
{
    private const int PlayerHp = 80;

    // ---- CMD-01: ModifyPreBlockDamageTarget ----

    public static void Test_V0113DamagePath_PreBlockTargetSoaksAPoweredHitAndOverkillGoesToBlockThenHp()
    {
        var cs = NewCombat();
        var m = cs.Monsters[0];
        var pet = AddPet(cs, 6);
        var probe = Attach(pet, new PreBlockProbePower());
        cs.Player.Block = 3;
        var results = CreatureCmd.Damage(cs, cs.Player, 10m, ValueProp.Move, m, null, null);
        Assert.Equal(2, results.Count, "the pre-block result comes first, then the original target's");
        Assert.True(ReferenceEquals(pet, results[0].Receiver));
        Assert.Equal(6, results[0].UnblockedDamage);
        Assert.Equal(4, results[0].OverkillDamage);
        Assert.Equal(0, results[0].BlockedDamage);
        Assert.True(results[0].WasTargetKilled);
        Assert.True(pet.IsDead);
        Assert.True(ReferenceEquals(cs.Player, results[1].Receiver));
        Assert.Equal(3, results[1].BlockedDamage, "the overkill (4) meets the owner's block (3)");
        Assert.Equal(1, results[1].UnblockedDamage);
        Assert.True(results[1].WasBlockBroken);
        Assert.False(results[1].WasFullyBlocked);
        Assert.Equal(0, cs.Player.Block);
        Assert.Equal(PlayerHp - 1, cs.Player.CurrentHp);
        var history = cs.History.DamageReceivedEntries;
        Assert.Equal(2, history.Count);
        Assert.Equal(pet.CombatId, history[0].Result.ReceiverId, "CombatHistory.DamageReceived in result order (pre-block first)");
        Assert.Equal(cs.Player.CombatId, history[1].Result.ReceiverId);
        Assert.Equal(m.CombatId, history[0].DealerId);
        Assert.SequenceEqual(new[] { "10:Move" }, probe.Seen, "the hook is asked once per target with the props");

        // The dead pet no longer redirects (the listener answers its incoming target): the next hit is an ordinary one.
        var second = CreatureCmd.Damage(cs, cs.Player, 5m, ValueProp.Move, m, null, null);
        Assert.Equal(1, second.Count);
        Assert.Equal(PlayerHp - 6, cs.Player.CurrentHp);
    }

    public static void Test_V0113DamagePath_PreBlockHookReceivesTheUnmodifiedAmountAndTheTargetLosesTheModifiedOne()
    {
        var cs = NewCombat();
        var m = cs.Monsters[0];
        var pet = AddPet(cs, 30);
        var probe = Attach(pet, new PreBlockProbePower());
        Assert.NotNull(PowerCmd.Apply<StrengthPower>(cs, m, 3m, m, null));
        cs.Player.Block = 5;
        var results = CreatureCmd.Damage(cs, cs.Player, 10m, ValueProp.Move, m, null, null);
        Assert.SequenceEqual(new[] { "10:Move" }, probe.Seen, "Hook.ModifyPreBlockDamageTarget gets `amount`, not modifiedAmount (CreatureCmd.cs:3994)");
        Assert.Equal(30 - 13, pet.CurrentHp, "the pre-block target loses the modified amount (10 + 3 Strength)");
        Assert.Equal(2, results.Count);
        Assert.Equal(0, results[0].OverkillDamage);
        Assert.Equal(0, results[1].BlockedDamage, "nothing is left for block");
        Assert.Equal(0, results[1].UnblockedDamage);
        Assert.True(results[1].WasFullyBlocked, "the owner's untouched block still marks the hit fully blocked (CreatureCmd.cs:4017)");
        Assert.Equal(5, cs.Player.Block);
        Assert.Equal(PlayerHp, cs.Player.CurrentHp);
    }

    public static void Test_V0113DamagePath_PreBlockProbeIgnoresUnpoweredDamage()
    {
        var cs = NewCombat();
        var m = cs.Monsters[0];
        var pet = AddPet(cs, 6);
        var probe = Attach(pet, new PreBlockProbePower());
        cs.Player.Block = 2;
        var results = CreatureCmd.Damage(cs, cs.Player, 5m, ValueProp.Move | ValueProp.Unpowered, m, null, null);
        Assert.Equal(1, results.Count, "no pre-block result when every listener answers null");
        Assert.Equal(6, pet.CurrentHp);
        Assert.Equal(PlayerHp - 3, cs.Player.CurrentHp);
        Assert.SequenceEqual(new[] { "5:Unpowered, Move" }, probe.Seen, "the hook is still asked");
    }

    public static void Test_V0113DamagePath_PreBlockFoldStartsFromNullAndPassesEachAnswerOn()
    {
        var cs = NewCombat();
        var m = cs.Monsters[0];
        var a = AddPet(cs, 20);
        var b = AddPet(cs, 20);
        var log = new List<string>();
        Attach(a, new FoldProbePower(log, "A"));
        Attach(b, new FoldProbePower(log, "B"));
        var answer = Hook.ModifyPreBlockDamageTarget(cs, cs.Player, 7m, ValueProp.Move, m);
        Assert.Equal(2, log.Count);
        Assert.True(log[0].EndsWith("<-null", StringComparison.Ordinal), "the fold starts from null: " + log[0]);
        string first = log[0].Substring(0, 1);
        string firstOwnerId = first == "A" ? a.CombatId.ToString() : b.CombatId.ToString();
        Assert.True(log[1].EndsWith("<-" + firstOwnerId, StringComparison.Ordinal), "the second listener sees the first answer: " + log[1]);
        var second = log[1].Substring(0, 1) == "A" ? a : b;
        Assert.True(ReferenceEquals(second, answer), "the last listener's answer wins");
        Assert.Null(Hook.ModifyPreBlockDamageTarget(null, cs.Player, 7m, ValueProp.Move, m), "a null combat state gives null (Hook.cs:11536)");
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113DamagePath_V0111HasNoPreBlockStep()
    {
        var cs = NewCombat();
        var m = cs.Monsters[0];
        var pet = AddPet(cs, 6);
        var probe = Attach(pet, new PreBlockProbePower());
        cs.Player.Block = 3;
        var results = CreatureCmd.Damage(cs, cs.Player, 10m, ValueProp.Move, m, null, null);
        Assert.Equal(1, results.Count);
        Assert.Equal(0, probe.Seen.Count, "v0.111.0 never asks the pre-block hook");
        Assert.Equal(6, pet.CurrentHp);
        Assert.Equal(3, results[0].BlockedDamage);
        Assert.Equal(PlayerHp - 7, cs.Player.CurrentHp);
    }

    // ---- helpers ----

    private static CombatState NewCombat(int monsterHp = 50)
    {
        var player = new PlayerState(0, "IRONCLAD", PlayerHp, PlayerHp, 3);
        var cs = new CombatState(player, "V0113_DAMAGE_PATH_TEST", 0, new RunRngSet(new Rng(4242UL)));
        cs.IsInProgress = true;
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble("V0113_DAMAGE_PATH_MONSTER", monsterHp), monsterHp, monsterHp, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    private static MonsterState AddPet(CombatState cs, int hp)
    {
        var pet = new MonsterState(cs.AllocateCreatureId(), new MonsterDouble("V0113_DAMAGE_PATH_PET", hp), hp, hp, null, null)
        {
            Side = CombatSide.Player,
            PetOwnerId = cs.Player.CombatId
        };
        cs.AddAlly(pet);
        cs.Player.PetIds.Add(pet.CombatId);
        return pet;
    }

    private static T Attach<T>(CreatureState owner, T power) where T : PowerModel
    {
        power.ApplyInternal(owner, 1m);
        return power;
    }

    private sealed class MonsterDouble : MonsterDef
    {
        private readonly int _hp;

        public MonsterDouble(string id, int hp)
            : base(id)
        {
            _hp = hp;
        }

        public override int MinInitialHp(CombatState cs) => _hp;

        public override int MaxInitialHp(CombatState cs) => _hp;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self)
        {
            var move = new MoveStateDef("V0113_DAMAGE_PATH_NOTHING", static (_, _, _) => { });
            move.FollowUpState = move;
            return new MonsterMoveStateMachineDef(new AiStateDef[] { move }, move);
        }
    }

    /// <summary>Test-only listener with the shape of v0.113.0 Models.Powers/WuppysLoyaltyPower.cs:28-43.</summary>
    private sealed class PreBlockProbePower : PowerModel
    {
        public List<string> Seen { get; } = new();

        public override string Id => "V0113_PRE_BLOCK_PROBE_POWER";

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

        public override CreatureState? ModifyPreBlockDamageTarget(CombatState cs, CreatureState originalTarget, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer)
        {
            var owner = Owner;
            if (!ReferenceEquals(originalTarget, CombatStatus.PetOwnerOf(cs, owner)))
            {
                return target;
            }
            Seen.Add(((int)amount).ToString() + ":" + props.ToString());
            if (owner.IsDead || !props.IsPoweredAttack())
            {
                return target;
            }
            return owner;
        }

    }

    private sealed class FoldProbePower : PowerModel
    {
        private readonly List<string> _log;
        private readonly string _name;

        public FoldProbePower(List<string> log, string name)
        {
            _log = log;
            _name = name;
        }

        public override string Id => "V0113_FOLD_PROBE_POWER_" + _name;

        public override PowerType Type => PowerType.Buff;

        public override PowerStackType StackType => PowerStackType.Single;

        public override PowerInstanceType InstanceType => PowerInstanceType.Instanced;

        public override CreatureState? ModifyPreBlockDamageTarget(CombatState cs, CreatureState originalTarget, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer)
        {
            _log.Add(_name + "<-" + (target == null ? "null" : target.CombatId.ToString()));
            return Owner;
        }
    }
}

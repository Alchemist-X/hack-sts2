using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Potions;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// v0.111.0 -> v0.113.0, batch 3 (relics, potions, powers): sim/specs/content/v0113-batch3.md.
public static class Content_v0113_batch3Tests
{
    private static readonly string[] NewRelicIds =
    {
        "BATH_ROBES", "BATH_TOWEL", "MIGHTY_WINGS", "OBSIDIAN_VICE", "THUMBSCREW", "TORMENTOUS_COLLAR"
    };

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_B3_TEST_MONSTER")
        {
        }

        public override int MinInitialHp(CombatState cs) => 50;

        public override int MaxInitialHp(CombatState cs) => 50;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    [SimExclude]
    private sealed class CardDouble : CardDef
    {
        public CardDouble(string id, CardType type)
            : base(id, 1, type, CardRarity.Common, type == CardType.Attack ? TargetType.AnyEnemy : TargetType.Self)
        {
        }

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 80, 80, 3);
        var run = RunState.CreateStandalone(player, new RunRngSet(4243UL), 0, null);
        var cs = new CombatState(run, player, "V0113_B3_TEST");
        cs.IsInProgress = true;
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble(), 50, 50, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    private static T Equip<T>(CombatState cs, T relic) where T : RelicModel
    {
        relic.AttachTo(cs.Player);
        cs.Player.Relics.Add(relic);
        return relic;
    }

    private static CardInstance AddCard(CombatState cs, CardPile pile, CardDef def)
    {
        var card = new CardInstance(def, cs.AllocateCardInstanceId());
        card.AttachTo(cs.Player);
        pile.AddInternal(card);
        return card;
    }

    public static void Test_V0113B3_NewModelsAreRegistered()
    {
        foreach (var id in NewRelicIds)
        {
            Assert.True(RelicRegistry.Models.Contains(id), $"relic {id} is not registered");
            Assert.Equal(id, RelicRegistry.Create(id).Id);
        }
        Assert.Equal(ExtraTurnPower.PowerId, PowerRegistry.Create(ExtraTurnPower.PowerId).Id);
        Assert.True(PowerRegistry.Create(AmbergrisPower.PowerId) is AmbergrisPower, "AMBERGRIS_POWER keeps its id (old saves)");
    }

    public static void Test_V0113B3_AmbergrisAppliesVisibleExtraTurnPower()
    {
        Assert.Equal("EXTRA_TURN_POWER", Ambergris.AmbergrisPowerId);
        var cs = NewCombat();
        var power = Assert.NotNull(PowerCmd.Apply<ExtraTurnPower>(cs, cs.Player, 1m, cs.Player, null));
        Assert.True(power.IsVisible, "ExtraTurnPower is drawn (Models.Powers/ExtraTurnPower.cs:87)");
        Assert.True(power.ShouldTakeExtraTurn(cs, cs.Player));
        power.AfterTakingExtraTurn(cs, cs.Player);
        Assert.False(cs.Player.HasPower<ExtraTurnPower>(), "decremented to zero after the extra turn");
    }

    public static void Test_V0113B3_ThumbscrewAddsAHitToMultiHitAttacks()
    {
        var cs = NewCombat();
        var relic = Equip(cs, new Thumbscrew());
        var attack = AddCard(cs, cs.Player.Hand, new CardDouble("V0113_B3_ATTACK", CardType.Attack));
        var skill = AddCard(cs, cs.Player.Hand, new CardDouble("V0113_B3_SKILL", CardType.Skill));
        var multi = DamageCmd.Attack(cs, 1m).FromCard(attack, null);
        Assert.Equal(3, relic.ModifyAttackHitCount(cs, multi, 2), "2 hits become 3");
        Assert.Equal(1, relic.ModifyAttackHitCount(cs, multi, 1), "single hits are unchanged");
        var fromSkill = DamageCmd.Attack(cs, 1m).FromCard(skill, null);
        Assert.Equal(2, relic.ModifyAttackHitCount(cs, fromSkill, 2), "only Attack cards");
    }

    public static void Test_V0113B3_ObsidianViceDamagesPerCardInHand()
    {
        var cs = NewCombat();
        var relic = Equip(cs, new ObsidianVice());
        var monster = cs.Monsters[0];
        relic.BeforeSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(50, monster.CurrentHp, "empty hand: nothing");
        for (int i = 0; i < 3; i++)
        {
            AddCard(cs, cs.Player.Hand, new CardDouble("V0113_B3_SKILL", CardType.Skill));
        }
        relic.BeforeSideTurnEnd(cs, CombatSide.Enemy, new CreatureState[] { monster });
        Assert.Equal(50, monster.CurrentHp, "only at the owner's turn end");
        relic.BeforeSideTurnEnd(cs, CombatSide.Player, new CreatureState[] { cs.Player });
        Assert.Equal(47, monster.CurrentHp, "1 damage per card in hand");
    }

    public static void Test_V0113B3_MightyWingsNeedsThirtyDamage()
    {
        var cs = NewCombat();
        var relic = Equip(cs, new MightyWings());
        var monster = cs.Monsters[0];
        relic.AfterDamageGiven(cs, cs.Player, new DamageResult(monster, ValueProp.Move) { UnblockedDamage = 20, BlockedDamage = 9 }, ValueProp.Move, monster, null);
        Assert.Equal(0, cs.Player.GetPowerAmount<StrengthPower>(), "29 total is below the threshold");
        relic.AfterDamageGiven(cs, cs.Player, new DamageResult(monster, ValueProp.Move) { UnblockedDamage = 20, BlockedDamage = 10 }, ValueProp.Move, monster, null);
        Assert.Equal(2, cs.Player.GetPowerAmount<StrengthPower>(), "blocked + unblocked counts");
        relic.AfterDamageGiven(cs, cs.Player, new DamageResult(monster, ValueProp.Unpowered) { UnblockedDamage = 40 }, ValueProp.Unpowered, monster, null);
        Assert.Equal(2, cs.Player.GetPowerAmount<StrengthPower>(), "unpowered damage does not count");
    }

    public static void Test_V0113B3_BathTowelHealsOnTheFirstTurnOnly()
    {
        var cs = NewCombat();
        var relic = Equip(cs, new BathTowel());
        cs.Player.CurrentHp = 50;
        cs.Player.TurnNumber = 1;
        relic.AfterPlayerTurnStartLate(cs, cs.Player);
        Assert.Equal(58, cs.Player.CurrentHp);
        cs.Player.TurnNumber = 2;
        relic.AfterPlayerTurnStartLate(cs, cs.Player);
        Assert.Equal(58, cs.Player.CurrentHp, "turn 2: nothing");
    }

    public static void Test_V0113B3_BrilliantScarfNeedsSixCards()
    {
        Assert.Equal(6, new BrilliantScarf().DynamicVars.Cards.IntValue);
    }
}

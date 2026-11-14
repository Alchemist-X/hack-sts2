using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// v0.111.0 -> v0.113.0 card changes (batch 2 of the migration). Citations: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards.
public static class Content_v0113_cardsTests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    public static void Test_Content_v0113_cards_ValueChangesFollowTheNewDecompile()
    {
        var phantomBlades = new CardInstance(CardRegistry.Get(PhantomBlades.CardId), 1);
        Assert.Equal(8m, phantomBlades.Vars[PhantomBlades.PhantomBladesPowerKey].BaseValue, "PhantomBlades.cs:118 power 8");

        var speedster = new CardInstance(CardRegistry.Get(Speedster.CardId), 2);
        Assert.Equal(3m, speedster.Vars[Speedster.PowerVarName].BaseValue, "Speedster.cs:81 power 3");

        var salvo = new CardInstance(CardRegistry.Get(Salvo.CardId), 3);
        Assert.Equal(10m, salvo.Vars.Damage.BaseValue, "Salvo.cs:120 damage 10");

        var diveBomb = new CardInstance(CardRegistry.Get(MinionDiveBomb.CardId), 4);
        Assert.Equal(11m, diveBomb.Vars.Damage.BaseValue, "MinionDiveBomb.cs:119 damage 11");
        diveBomb.Upgrade();
        Assert.Equal(13m, diveBomb.Vars.Damage.BaseValue, "MinionDiveBomb.cs:145 upgrade +2");

        var enlightenment = new CardInstance(CardRegistry.Get(Enlightenment.CardId), 5);
        Assert.False(enlightenment.HasKeyword(CardKeyword.Exhaust), "Enlightenment lost Exhaust");

        var dowsing = new CardInstance(CardRegistry.Get(Dowsing.CardId), 6);
        Assert.Equal(4m, dowsing.Vars[Dowsing.RoomsKey].BaseValue, "Dowsing.cs:105 Rooms 4");

        var mementoMori = new CardInstance(CardRegistry.Get(MementoMori.CardId), 7);
        Assert.Equal(3, mementoMori.EnergyCost.Base, "MementoMori.cs:101 cost 3");
        Assert.Equal(TargetType.RandomEnemy, mementoMori.TargetType, "MementoMori.cs:101 RandomEnemy");
        Assert.True(mementoMori.HasKeyword(CardKeyword.Sly), "MementoMori.cs:96 Sly");
        Assert.Equal(19m, mementoMori.Vars.Damage.BaseValue, "MementoMori.cs:98 damage 19");
        mementoMori.Upgrade();
        Assert.Equal(23m, mementoMori.Vars.Damage.BaseValue, "MementoMori.cs:122 upgrade +4");

        var expectAFight = new CardInstance(CardRegistry.Get(ExpectAFight.CardId), 8);
        Assert.Equal(15m, expectAFight.Vars.Block.BaseValue, "ExpectAFight.cs:136 block 15");
        Assert.Equal(1m, expectAFight.Vars.Energy.BaseValue, "ExpectAFight.cs:137 energy 1");
        expectAFight.Upgrade();
        Assert.Equal(20m, expectAFight.Vars.Block.BaseValue, "ExpectAFight.cs:161 upgrade +5");
    }

    public static void Test_Content_v0113_cards_MementoMoriHitsTheLowestHpEnemy()
    {
        var cs = NewCombat();
        var healthy = AddMonster(cs, 40);
        var weak = AddMonster(cs, 25);
        var mementoMori = cs.CreateCard(MementoMori.CardId, cs.Player);
        mementoMori.OnPlay(cs, new CardPlay(cs, mementoMori, null));
        Assert.Equal(40, healthy.CurrentHp, "the healthier enemy is not hit");
        Assert.Equal(6, weak.CurrentHp, "19 damage at the lowest-HP enemy");
    }

    public static void Test_Content_v0113_cards_ExpectAFightBlocksAndDiscountsAttacksInHand()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var strike = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        cs.Player.Hand.AddInternal(strike);
        var expectAFight = cs.CreateCard(ExpectAFight.CardId, cs.Player);
        expectAFight.OnPlay(cs, new CardPlay(cs, expectAFight, null));
        Assert.Equal(15, cs.Player.Block, "flat Block 15");
        Assert.Equal(0, strike.EnergyCost.GetWithModifiers(cs, strike, CostModifiers.All), "Strike costs 1 less until played");
    }

    public static void Test_Content_v0113_cards_ForgottenRitualNeedsAnExhaustThisTurn()
    {
        var cs = NewCombat();
        AddMonster(cs);
        var ritual = cs.CreateCard(ForgottenRitual.CardId, cs.Player);
        ritual.OnPlay(cs, new CardPlay(cs, ritual, null));
        Assert.Equal(3, cs.Player.Energy, "no energy without an exhaust this turn");

        var fodder = cs.CreateCard(StrikeIronclad.CardId, cs.Player);
        cs.History.AppendCardExhausted(cs, fodder);
        ritual.OnPlay(cs, new CardPlay(cs, ritual, null));
        Assert.Equal(6, cs.Player.Energy, "3 energy after the owner exhausted a card");
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, StartingDecks.IroncladStartingHp, StartingDecks.IroncladStartingHp, StartingDecks.IroncladMaxEnergy);
        player.Energy = 3;
        var cs = new CombatState(player, "CONTENT_V0113_CARDS", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("CONTENT_V0113_CARDS_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("CONTENT_V0113_CARDS_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}

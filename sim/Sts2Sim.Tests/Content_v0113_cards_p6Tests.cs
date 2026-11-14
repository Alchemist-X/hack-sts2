using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

// v0.111.0 -> v0.113.0 batch 2, second porter (bottom of the list): tarot tokens.
// Citations: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards.
public static class Content_v0113_cards_p6Tests
{
    private static readonly DummyMonster DummyMonsterDef = new();

    public static void Test_Content_v0113_cards_p6_TarotTokensAreVersionExclusive()
    {
        var newDefs = new CardDef[] { new WheelOfFortune(), new TheWorld(), new TheTower(), new TheSun(), new TheStar(),
            new TheMoon(), new TheMagician(), new TheLovers(), new TheHighPriestess() };
        foreach (var def in newDefs)
        {
            Assert.True(CardRegistry.TryGet(def.Id, out _), $"{def.Id} is in the {GameVersions.Default} registry");
            Assert.False(GameVersions.IsIncluded(def.GetType(), GameVersions.V0111), $"{def.Id} stays out of the 0.111.0 registry");
            Assert.True(GameVersions.IsIncluded(def.GetType(), "0.113.0"), $"{def.Id} is in the 0.113.0 registry");
            Assert.Equal(def.Id, DeterministicHash.Slugify(def.GetType().Name), $"{def.Id} slug");
            Assert.Equal(CardRarity.Token, def.Rarity, $"{def.Id} token");
            var card = new CardInstance(def, 1);
            Assert.Equal(0, card.EnergyCost.Base, $"{def.Id} cost 0");
            Assert.True(card.HasKeyword(CardKeyword.Exhaust), $"{def.Id} exhausts");
        }
        Assert.True(new CardInstance(new TheHighPriestess(), 2).HasKeyword(CardKeyword.Retain), "TheHighPriestess.cs:80-83 Retain");
    }

    public static void Test_Content_v0113_cards_p6_TarotValuesFollowTheDecompile()
    {
        (CardDef def, string key, decimal value, decimal upgraded)[] rows =
        {
            (new WheelOfFortune(), "Cards", 7m, 9m),
            (new TheWorld(), "Cards", 5m, 7m),
            (new TheSun(), "Cards", 2m, 3m),
            (new TheSun(), "Energy", 2m, 3m),
            (new TheStar(), "Cards", 3m, 4m),
            (new TheStar(), "Energy", 3m, 4m),
            (new TheMagician(), "Repeat", 3m, 4m),
            (new TheHighPriestess(), "Cards", 4m, 5m),
            (new TheTower(), "ExtraDamage", 2m, 3m),
        };
        int n = 10;
        foreach (var (def, key, value, upgraded) in rows)
        {
            var card = new CardInstance(def, n++);
            Assert.Equal(value, card.Vars[key].BaseValue, $"{def.Id} {key}");
            card.Upgrade();
            Assert.Equal(upgraded, card.Vars[key].BaseValue, $"{def.Id}+ {key}");
        }
    }

    public static void Test_Content_v0113_cards_p6_WheelOfFortuneDiscardsHandAndDraws()
    {
        var cs = NewCombat();
        FillDraw(cs, 12);
        for (int i = 0; i < 3; i++)
        {
            cs.Player.Hand.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        var wheel = cs.CreateCard(new WheelOfFortune(), cs.Player);
        wheel.OnPlay(cs, new CardPlay(cs, wheel, null));
        Assert.Equal(3, cs.Player.DiscardPile.Cards.Count, "the 3 hand cards are discarded");
        Assert.Equal(7, cs.Player.Hand.Cards.Count, "then 7 are drawn");

        var empty = NewCombat();
        FillDraw(empty, 12);
        var wheel2 = empty.CreateCard(new WheelOfFortune(), empty.Player);
        wheel2.OnPlay(empty, new CardPlay(empty, wheel2, null));
        Assert.Equal(7, empty.Player.Hand.Cards.Count, "empty hand: plain draw of 7");
    }

    public static void Test_Content_v0113_cards_p6_TheWorldReturnsDiscardsUpToHandRoom()
    {
        var cs = NewCombat();
        for (int i = 0; i < 8; i++)
        {
            cs.Player.DiscardPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        }
        for (int i = 0; i < 7; i++)
        {
            cs.Player.Hand.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        var world = cs.CreateCard(new TheWorld(), cs.Player);
        world.OnPlay(cs, new CardPlay(cs, world, null));
        Assert.Equal(10, cs.Player.Hand.Cards.Count, "min(5, 10 - 7) = 3 cards return");
        Assert.Equal(5, cs.Player.DiscardPile.Cards.Count, "5 stay in the discard pile");
    }

    public static void Test_Content_v0113_cards_p6_TheTowerScalesWithTotalFloor()
    {
        var cs = NewCombat();
        for (int i = 0; i < 4; i++)
        {
            cs.Run.MapPointHistory.Add(new MapPointHistoryEntry(MapPointType.Monster));
        }
        var monster = AddMonster(cs, 40);
        var tower = cs.CreateCard(new TheTower(), cs.Player);
        cs.Player.Hand.AddInternal(tower); // CalculatedVar.Calculate counts the multiplier only for an in-combat card
        tower.OnPlay(cs, new CardPlay(cs, tower, monster));
        Assert.Equal(32, monster.CurrentHp, "0 + 2 x TotalFloor 4 = 8");
    }

    public static void Test_Content_v0113_cards_p6_TheSunDrawsGainsEnergyAndAddsSoot()
    {
        var cs = NewCombat();
        FillDraw(cs, 5);
        var sun = cs.CreateCard(new TheSun(), cs.Player);
        sun.OnPlay(cs, new CardPlay(cs, sun, null));
        Assert.Equal(2, cs.Player.Hand.Cards.Count, "draws 2");
        Assert.Equal(5, cs.Player.Energy, "3 + 2 energy");
        Assert.Equal(1, cs.Player.DiscardPile.Cards.Count(c => c.Id == Soot.CardId), "one Soot in the discard pile");
    }

    public static void Test_Content_v0113_cards_p6_TheStarAppliesNextTurnPowers()
    {
        var cs = NewCombat();
        var star = cs.CreateCard(new TheStar(), cs.Player);
        star.OnPlay(cs, new CardPlay(cs, star, null));
        Assert.Equal(3, cs.Player.GetPowerAmount<DrawCardsNextTurnPower>(), "3 draw next turn");
        Assert.Equal(3, cs.Player.GetPowerAmount<EnergyNextTurnPower>(), "3 energy next turn");
    }

    public static void Test_Content_v0113_cards_p6_TheMoonFillsHandWithUpgradedShivs()
    {
        var cs = NewCombat();
        cs.Player.Hand.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        var moon = cs.CreateCard(new TheMoon(), cs.Player);
        moon.Upgrade();
        moon.OnPlay(cs, new CardPlay(cs, moon, null));
        var shivs = cs.Player.Hand.Cards.Where(c => c.Id == Shiv.CardId).ToList();
        Assert.Equal(9, shivs.Count, "fills the 9 free slots");
        Assert.True(shivs.All(c => c.IsUpgraded), "upgraded TheMoon upgrades the Shivs");
    }

    public static void Test_Content_v0113_cards_p6_TheMagicianAddsSlotsThenChannels()
    {
        var cs = NewCombat();
        int before = cs.Player.OrbQueue.Capacity;
        var magician = cs.CreateCard(new TheMagician(), cs.Player);
        magician.OnPlay(cs, new CardPlay(cs, magician, null));
        Assert.Equal(before + 3, cs.Player.OrbQueue.Capacity, "3 orb slots");
        Assert.Equal(Math.Min(3, before + 3), cs.Player.OrbQueue.Orbs.Count, "3 orbs channeled");
    }

    public static void Test_Content_v0113_cards_p6_TheHighPriestessDraws()
    {
        var cs = NewCombat();
        FillDraw(cs, 6);
        var priestess = cs.CreateCard(new TheHighPriestess(), cs.Player);
        priestess.OnPlay(cs, new CardPlay(cs, priestess, null));
        Assert.Equal(4, cs.Player.Hand.Cards.Count, "draws 4");
    }

    public static void Test_Content_v0113_cards_p6_TheLoversFillsHandFromOtherPools()
    {
        var cs = NewCombat();
        for (int i = 0; i < 6; i++)
        {
            cs.Player.Hand.AddInternal(cs.CreateCard(StrikeIronclad.CardId, cs.Player));
        }
        var lovers = cs.CreateCard(new TheLovers(), cs.Player);
        lovers.OnPlay(cs, new CardPlay(cs, lovers, null));
        Assert.Equal(10, cs.Player.Hand.Cards.Count, "fills the 4 free slots");
        var ironcladPool = CardPools.ForCharacter(StartingDecks.IroncladCharacterId).GetUnlockedCards(cs.Run.Unlocks, CardPools.MultiplayerConstraintFor(cs.Run)).Select(d => d.Id).ToHashSet();
        if (cs.Run.Unlocks.CharacterCardPools.Count > 1)
        {
            Assert.True(cs.Player.Hand.Cards.Skip(6).All(c => !ironcladPool.Contains(c.Id)), "own pool removed when others are unlocked");
        }
    }

    private static void FillDraw(CombatState cs, int count)
    {
        for (int i = 0; i < count; i++)
        {
            cs.Player.DrawPile.AddInternal(cs.CreateCard(DefendIronclad.CardId, cs.Player));
        }
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, StartingDecks.IroncladStartingHp, StartingDecks.IroncladStartingHp, StartingDecks.IroncladMaxEnergy);
        player.Energy = 3;
        var cs = new CombatState(player, "CONTENT_V0113_CARDS_P6", 0, new RunRngSet(new Rng(1UL)));
        cs.NextCreatureId = 1;
        cs.IsInProgress = true;
        AddMonster(cs, 40); // a living enemy keeps the combat from counting as over
        return cs;
    }

    private static MonsterState AddMonster(CombatState cs, int hp = 40)
    {
        var monster = new MonsterState(cs.AllocateCreatureId(), DummyMonsterDef, hp, hp, null, null);
        var idle = new MoveStateDef("CONTENT_V0113_CARDS_P6_IDLE", static (_, _, _) => { });
        monster.InitAi(new MonsterAiRuntime(new MonsterMoveStateMachineDef(new AiStateDef[] { idle }, idle)));
        cs.Monsters.Add(monster);
        return monster;
    }

    private sealed class DummyMonster : MonsterDef
    {
        public DummyMonster()
            : base("CONTENT_V0113_CARDS_P6_DUMMY")
        {
        }

        public override int MinInitialHp(CombatState cs) => 40;

        public override int MaxInitialHp(CombatState cs) => 40;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }
}

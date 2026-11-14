using System.Reflection;
using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Choice;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Potions;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.111.0 -> v0.113.0 kernel audit, small items: CMD-04 (stars skip rule), CMD-05 (no hand / combat-pile selection for a
/// dead player), HOOK-01 (removed turn-end cards are skipped), HOOK-03 (Ambergris power per version), ANCIENT-01 (Vakuu
/// option draw per version), RUN-01 (last-act boss rooms keep their ExtraRewards), RUN-02 (shop removal order). Each v0.113.0
/// rule is checked next to its v0.111.0 twin ([RulesVersion("0.111.0")]).
/// </summary>
public static class V0113SmallFixesTests
{
    private const string V0111 = "0.111.0";

    private sealed class MonsterDouble : MonsterDef
    {
        public MonsterDouble()
            : base("V0113_SMALL_TEST_MONSTER")
        {
        }

        public override int MinInitialHp(CombatState cs) => 50;

        public override int MaxInitialHp(CombatState cs) => 50;

        public override MonsterMoveStateMachineDef GenerateMoveStateMachine(CombatState cs, MonsterState self) => throw new NotSupportedException();
    }

    [SimExclude]
    private sealed class SkillDouble : CardDef
    {
        public SkillDouble(string id)
            : base(id, 1, CardType.Skill, CardRarity.Common, TargetType.Self)
        {
        }

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }
    }

    /// <summary>A card with a turn-end-in-hand effect that logs itself and may remove another card from combat.</summary>
    [SimExclude]
    private sealed class TurnEndDouble : CardDef
    {
        private readonly List<string> _log;

        public TurnEndDouble(string id, List<string> log)
            : base(id, 1, CardType.Status, CardRarity.Status, TargetType.None)
        {
            _log = log;
        }

        public CardInstance? Victim { get; set; }

        public override bool HasTurnEndInHandEffect => true;

        public override void OnPlay(CombatState cs, CardPlay play)
        {
        }

        public override void OnTurnEndInHand(CombatState cs, CardInstance card)
        {
            _log.Add(Id);
            if (Victim != null)
            {
                CardPileCmd.RemoveFromCombat(cs, Victim);
            }
        }
    }

    private static CombatState NewCombat()
    {
        var player = new PlayerState(0, CardPools.SilentCharacterId, 70, 70, 3) { Energy = 3 };
        var run = RunState.CreateStandalone(player, new RunRngSet(4244UL), 0, null);
        var cs = new CombatState(run, player, "V0113_SMALL_TEST");
        cs.IsInProgress = true;
        cs.Monsters.Add(new MonsterState(1, new MonsterDouble(), 50, 50, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    private static CardInstance AddCard(CombatState cs, CardPile pile, CardDef def)
    {
        var card = new CardInstance(def, cs.AllocateCardInstanceId());
        card.AttachTo(cs.Player);
        pile.AddInternal(card);
        return card;
    }

    private static ChoiceSource Source() => ChoiceSource.For("V0113_SMALL_TEST", ChoiceSource.NoInstance, "Probe");

    // ---------------------------------------------------------------------------------------------- CMD-04 stars

    private static void MakeOver(CombatState cs)
    {
        cs.IsInProgress = false;
        cs.Outcome = CombatOutcome.Victory;
        Assert.False(CombatStatus.IsEnding(cs), "a finished combat is not in the ending window");
        Assert.True(CombatStatus.IsOverOrEnding(cs));
    }

    public static void Test_V0113Small_StarsSkippedOnceTheCombatIsOver()
    {
        // v0.113.0 Commands/PlayerCmd.cs:390, :859: CombatManager.ShouldSkipCombatEffect = IsOverOrEnding && !IsStarting.
        var cs = NewCombat();
        cs.Player.Stars = 4;
        MakeOver(cs);
        StarsCmd.GainStars(cs, cs.Player, 3m);
        Assert.Equal(4, cs.Player.Stars, "no star gain after the combat is over");
        StarsCmd.LoseStars(cs, cs.Player, 2m);
        Assert.Equal(4, cs.Player.Stars, "no star loss after the combat is over");
        Assert.Equal(0, cs.History.StarsModifiedEntries.Count);

        var starting = NewCombat();
        starting.IsInProgress = false;
        starting.IsStarting = true;
        StarsCmd.GainStars(starting, starting.Player, 3m);
        Assert.Equal(3, starting.Player.Stars, "a combat being set up is not skipped (!IsStarting)");
        StarsCmd.LoseStars(starting, starting.Player, 1m);
        Assert.Equal(2, starting.Player.Stars);
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_StarsV0111OnlySkipWhileEnding()
    {
        var cs = NewCombat();
        Assert.False(cs.IsV0113);
        cs.Player.Stars = 4;
        MakeOver(cs);
        StarsCmd.GainStars(cs, cs.Player, 3m);
        Assert.Equal(7, cs.Player.Stars, "v0.111.0 tested IsEnding only, which is false once the combat is over");
        StarsCmd.LoseStars(cs, cs.Player, 2m);
        Assert.Equal(5, cs.Player.Stars);

        var ending = NewCombat();
        ending.Outcome = CombatOutcome.Defeat;
        Assert.True(CombatStatus.IsEnding(ending));
        StarsCmd.GainStars(ending, ending.Player, 3m);
        Assert.Equal(0, ending.Player.Stars, "the ending window still skips");
    }

    // ---------------------------------------------------------------------------------------------- CMD-05 dead player

    public static void Test_V0113Small_DeadPlayerSelectsNothingFromHandOrCombatPile()
    {
        // v0.113.0 Commands/CardSelectCmd.cs:3276 (FromCombatPile) and :3597 (FromHand): empty, no prompt.
        var cs = NewCombat();
        var player = cs.Player;
        for (int i = 0; i < 3; i++)
        {
            AddCard(cs, player.Hand, new SkillDouble("V0113_SMALL_SKILL"));
            AddCard(cs, player.DrawPile, new SkillDouble("V0113_SMALL_SKILL"));
        }
        player.CurrentHp = 0;
        Assert.True(player.IsDead);
        Assert.False(CombatStatus.IsOverOrEnding(cs), "the combat itself is not ending: only the new guard applies");
        using (cs.Choice.PushContext(ChoiceContextKind.Throwing))
        {
            var prefs = new CardSelectorPrefs("K", 1) { RequireManualConfirmation = true };
            Assert.Equal(0, CardSelectCmd.FromHand(cs, player, prefs, null, Source()).Count());
            Assert.Equal(0, CardSelectCmd.FromHandForDiscard(cs, player, prefs, null, Source()).Count());
            Assert.Equal(0, CardSelectCmd.FromCombatPile(cs, player.DrawPile, player, prefs, Source()).Count());
            Assert.Equal(0, CardSelectCmd.FromCombatPile(cs, new CardPile(PileType.Deck), player, prefs, Source()).Count(),
                "the dead-player check comes before the combat-pile check (CardSelectCmd.cs:3276 then :3280)");
        }
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_DeadPlayerV0111StillPrompts()
    {
        var cs = NewCombat();
        var player = cs.Player;
        for (int i = 0; i < 3; i++)
        {
            AddCard(cs, player.Hand, new SkillDouble("V0113_SMALL_SKILL"));
            AddCard(cs, player.DrawPile, new SkillDouble("V0113_SMALL_SKILL"));
        }
        player.CurrentHp = 0;
        using (cs.Choice.PushContext(ChoiceContextKind.Throwing))
        {
            var prefs = new CardSelectorPrefs("K", 1) { RequireManualConfirmation = true };
            Assert.Throws<InvalidOperationException>(() => CardSelectCmd.FromHand(cs, player, prefs, null, Source()).ToList(), "v0.111.0: the hand prompt opens");
            Assert.Throws<InvalidOperationException>(() => CardSelectCmd.FromCombatPile(cs, player.DrawPile, player, prefs, Source()).ToList(), "v0.111.0: the pile prompt opens");
        }
    }

    // ---------------------------------------------------------------------------------------------- HOOK-01 turn-end cards

    private static readonly MethodInfo DoTurnEnd = typeof(CombatLoop).GetMethod("DoTurnEnd", BindingFlags.NonPublic | BindingFlags.Static)
        ?? throw new InvalidOperationException("CombatLoop.DoTurnEnd not found");

    private static (CombatState cs, List<string> log, CardInstance first, CardInstance second) TurnEndSetup()
    {
        var cs = NewCombat();
        var log = new List<string>();
        var firstDef = new TurnEndDouble("V0113_SMALL_TURN_END_A", log);
        var first = AddCard(cs, cs.Player.Hand, firstDef);
        var second = AddCard(cs, cs.Player.Hand, new TurnEndDouble("V0113_SMALL_TURN_END_B", log));
        firstDef.Victim = second;
        return (cs, log, first, second);
    }

    public static void Test_V0113Small_TurnEndCardRemovedByAnEarlierOneIsSkipped()
    {
        // v0.113.0 Combat/CombatManager.cs:1318: `if (!current.HasBeenRemovedFromState)` guards the turn-end effect.
        var (cs, log, first, second) = TurnEndSetup();
        DoTurnEnd.Invoke(null, new object[] { cs, cs.Player });
        Assert.SequenceEqual(new[] { "V0113_SMALL_TURN_END_A" }, log, "the removed card's effect does not run");
        Assert.True(second.HasBeenRemovedFromState);
        Assert.True(cs.Player.DiscardPile.Contains(first), "the first card resolves to the discard pile");
        Assert.False(cs.Player.DiscardPile.Contains(second), "the removed card is not moved to the result pile");
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_TurnEndCardV0111ResolvesEveryCard()
    {
        var (cs, log, first, second) = TurnEndSetup();
        DoTurnEnd.Invoke(null, new object[] { cs, cs.Player });
        Assert.SequenceEqual(new[] { "V0113_SMALL_TURN_END_A", "V0113_SMALL_TURN_END_B" }, log, "v0.111.0 had no check");
        Assert.True(cs.Player.DiscardPile.Contains(first));
    }

    // ---------------------------------------------------------------------------------------------- HOOK-03 Ambergris

    private static PotionModel Slot(CombatState cs, string id)
    {
        var potion = PotionRegistry.Create(id);
        potion.AttachTo(cs.Player);
        cs.Player.PotionSlots[0] = potion;
        return potion;
    }

    private static CombatState AmbergrisCombat()
    {
        var cs = NewCombat();
        cs.Run.Combat = cs;
        cs.Player.CurrentHp = 20;
        Slot(cs, Ambergris.PotionId).OnUseWrapper(cs.Run, cs.Player);
        return cs;
    }

    public static void Test_V0113Small_AmbergrisAppliesExtraTurnPower()
    {
        var cs = AmbergrisCombat();
        Assert.Equal(1, cs.Player.GetPowerAmount<ExtraTurnPower>(), "v0.113.0 Models.Potions/Ambergris.cs:92");
        Assert.False(cs.Player.HasPower<AmbergrisPower>());
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_AmbergrisV0111AppliesAmbergrisPower()
    {
        var cs = AmbergrisCombat();
        Assert.Equal(1, cs.Player.GetPowerAmount<AmbergrisPower>(), "v0.111.0 Models.Potions/Ambergris.cs:92");
        Assert.False(cs.Player.HasPower<ExtraTurnPower>());
        Assert.False(cs.Player.Powers.First(p => p is AmbergrisPower).IsVisible, "the v0.111.0 power is hidden");
    }

    // ---------------------------------------------------------------------------------------------- ANCIENT-01 Vakuu

    private static (RunState rs, Vakuu ev) BeginVakuu()
    {
        var player = new PlayerState(0, CardPools.SilentCharacterId, 70, 70, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(97531UL), 0, null);
        var ev = new Vakuu();
        ev.BeginEvent(rs, player, false);
        return (rs, ev);
    }

    private static Rng VakuuRng(RunState rs) => rs.NewRng(RngSeeds.Event(rs.Rng.Seed, false, 0, Vakuu.EventId));

    public static void Test_V0113Small_VakuuDrawsOneItemPerPool()
    {
        var (rs, ev) = BeginVakuu();
        var rng = VakuuRng(rs);
        var expected = new[] { rng.NextItem(Vakuu.Pool1Ids), rng.NextItem(Vakuu.Pool2Ids), rng.NextItem(Vakuu.Pool3Ids) };
        Assert.SequenceEqual(expected, ev.CurrentOptions.Select(o => o.RelicId), "v0.113.0 GetOptionsFromThreePools: one NextItem per pool");
        Assert.Equal(rng.Counter, ev.Rng!.Counter, "three draws");
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_VakuuV0111ShufflesEachPool()
    {
        var (rs, ev) = BeginVakuu();
        var rng = VakuuRng(rs);
        Assert.False(rng.ReseededShuffle);
        var p1 = Vakuu.Pool1Ids.ToList().UnstableShuffle(rng);
        var p2 = Vakuu.Pool2Ids.ToList().UnstableShuffle(rng);
        var p3 = Vakuu.Pool3Ids.ToList().UnstableShuffle(rng);
        Assert.SequenceEqual(new[] { p1[0], p2[0], p3[0] }, ev.CurrentOptions.Select(o => o.RelicId), "v0.111.0 Vakuu.cs:150-164: shuffle each pool, take the heads");
        Assert.Equal(rng.Counter, ev.Rng!.Counter, "the v0.111.0 draw count (2 + 2 + 3 swaps)");
    }

    // ---------------------------------------------------------------------------------------------- RUN-02 shop removal

    private static (RunState rs, PlayerState player, MerchantCardRemovalEntry entry, int deck) RemovalShop()
    {
        var rs = RunLoop.CreateForNewRun(new RunConfig("V0113-RUN02", CardPools.SilentCharacterId, 0));
        var player = rs.Players[0];
        player.Gold = 300;
        var entry = new MerchantCardRemovalEntry(rs, player);
        return (rs, player, entry, player.Deck.Count);
    }

    private static void RemovalPurchase(RunState rs, PlayerState player, MerchantCardRemovalEntry entry, int deck)
    {
        int cost = entry.GetCost(rs);
        Assert.Equal(75, cost);
        using (rs.Choice.PushSelectorScope(new VakuuCardSelector()))
        {
            Assert.True(entry.OnTryPurchaseWrapper(rs, null!));
        }
        Assert.Equal(300 - cost, player.Gold);
        Assert.Equal(deck - 1, player.Deck.Count);
        Assert.Equal(1, player.ExtraFields.CardShopRemovalsUsed);
        Assert.False(entry.IsStocked, "used after the purchase");
    }

    public static void Test_V0113Small_ShopRemovalRemovesThenPays()
    {
        // v0.113.0 Entities.Merchant/MerchantCardRemovalEntry.cs:291-331: RemoveFromDeck, CardShopRemovalsUsed++, LoseGold.
        var (rs, player, entry, deck) = RemovalShop();
        RemovalPurchase(rs, player, entry, deck);
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_ShopRemovalV0111SameEndState()
    {
        var (rs, player, entry, deck) = RemovalShop();
        RemovalPurchase(rs, player, entry, deck);
    }

    // ---------------------------------------------------------------------------------------------- RUN-01 last-act boss rewards

    private static EncounterDef AnyBoss() => EncounterRegistry.AllIds.Select(EncounterRegistry.Get).First(e => e.RoomType == RoomType.Boss && RewardsSet.ShouldGiveRewards(e));

    private static (RunState rs, PlayerState player, CombatRoom room) LastActBossRoom()
    {
        var rs = RunLoop.CreateForNewRun(new RunConfig("V0113-RUN01", CardPools.SilentCharacterId, 10));
        RunLoop.EnterAct(rs, rs.Acts.Count - 1);
        var room = new CombatRoom(AnyBoss(), RoomType.Boss);
        var player = rs.Players[0];
        room.AddExtraReward(new GoldReward(33, player));
        return (rs, player, room);
    }

    public static void Test_V0113Small_LastActBossRoomKeepsExtraRewards()
    {
        var (rs, player, room) = LastActBossRoom();
        var set = new RewardsSet(player).WithRewardsFromRoom(rs, room);
        Assert.Equal(1, set.Rewards.Count, "default rewards skipped, ExtraRewards kept (v0.113.0 Rewards/RewardsSet.cs:416-434)");
        Assert.True(ReferenceEquals(room.ExtraRewards[0], set.Rewards[0]));
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_LastActBossRoomV0111OffersNothing()
    {
        var (rs, player, room) = LastActBossRoom();
        var set = new RewardsSet(player).WithRewardsFromRoom(rs, room);
        Assert.Equal(0, set.Rewards.Count, "v0.111.0 Rewards/RewardsSet.cs:419-422 returned early");
    }

    private static void WinCurrentCombat(RunState rs, RunLoopState loop, Reward? extra)
    {
        RunLoop.AfterAction(rs, loop);
        Assert.Equal(RunPhase.Combat, loop.Phase);
        var cs = Assert.NotNull(rs.Combat);
        if (extra != null)
        {
            ((CombatRoom)RoomStack.CurrentRoom(rs)!).AddExtraReward(extra);
        }
        for (int guard = 0; guard < 8 && cs.IsInProgress; guard++)
        {
            CreatureCmd.Kill(cs, cs.Monsters.Where(m => m.IsAlive).Cast<CreatureState>().ToList(), force: true);
            CombatLoop.CheckWinCondition(cs);
        }
        Assert.False(cs.IsInProgress, $"{RoomStack.CurrentRoom(rs)!.ModelId}: combat won ({string.Join(",", cs.Monsters.Select(m => m.MonsterId + ":" + m.CurrentHp + (m.IsAlive ? "+" : "-")))}, starting {cs.IsStarting}, outcome {cs.Outcome})");
        RunLoop.AfterAction(rs, loop);
    }

    /// <summary>
    /// A10 (DoubleBoss) final act: a Hunt-style card reward added during the first boss fight is offered on that boss's
    /// terminal rewards screen; closing it opens the map with the second boss; after the second boss a gold extra reward is
    /// offered before the run moves to THE_ARCHITECT and the run is won. The win is unchanged: RunPhase.Victory in the
    /// victory room.
    /// </summary>
    public static void Test_V0113Small_A10FinalActBossRewardsThenVictory()
    {
        var (rs, loop, gold) = RunFinalAct(withExtras: true);
        Assert.Equal(gold + 40, rs.Players[0].Gold, "the gold extra reward after the last boss was claimed");
        Assert.Equal(RunPhase.Victory, loop.Phase);
    }

    [RulesVersion(V0111)]
    public static void Test_V0113Small_A10FinalActBossV0111EmptyScreens()
    {
        var (rs, loop, gold) = RunFinalAct(withExtras: true);
        Assert.Equal(gold, rs.Players[0].Gold, "v0.111.0 offers no extra reward in a last-act boss room");
        Assert.Equal(RunPhase.Victory, loop.Phase);
    }

    private static (RunState rs, RunLoopState loop, int gold) RunFinalAct(bool withExtras)
    {
        // TEST_SUBJECT_BOSS revives between phases, so killing it outright does not end the fight; use a seed whose two
        // last-act bosses end on a kill.
        RunState rs;
        int seed = 0;
        do
        {
            rs = RunLoop.CreateForNewRun(new RunConfig("V0113-RUN01-A10-" + seed++, CardPools.SilentCharacterId, 10));
        }
        while (rs.Acts[^1].Rooms.Boss?.Id == "TEST_SUBJECT_BOSS" || rs.Acts[^1].Rooms.SecondBoss?.Id == "TEST_SUBJECT_BOSS");
        var loop = new RunLoopState();
        RunLoop.EnterAct(rs, rs.Acts.Count - 1, loop);
        var map = Assert.NotNull(rs.Map);
        var second = Assert.NotNull(map.SecondBossMapPoint, "A10 has a second boss in the last act");
        var player = rs.Players[0];
        player.MaxHp = 1_000_000;
        player.CurrentHp = 1_000_000;
        int gold = player.Gold;
        bool v0113 = rs.IsV0113;

        // First boss of the last act.
        RunLoop.EnterMapCoord(rs, map.BossMapPoint.coord);
        Reward? hunt = withExtras ? new CardReward(player, CardCreationOptions.ForRoom(rs, player, RoomType.Boss), 3) : null;
        WinCurrentCombat(rs, loop, hunt);
        Assert.Equal(RunPhase.Rewards, loop.Phase, "a combat room always shows its terminal rewards screen");
        var set = Assert.NotNull(RunLegalActionGenerator.TopRewards(rs));
        Assert.True(set.IsTerminal);
        var buffer = new List<RunAction>();
        RunLegalActionGenerator.Fill(rs, loop, null, Array.Empty<int>(), buffer);
        Assert.True(buffer.Contains(RunAction.Of(RunActionKind.ProceedRewards)));
        if (v0113)
        {
            Assert.Equal(1, set.Rewards.Count, "only the card reward: default boss rewards are skipped in the last act");
            Assert.True(set.Rewards[0] is CardReward);
            Assert.True(buffer.Contains(RunAction.Of(RunActionKind.ClaimReward, 0)));
            RunActionExecutor.Execute(rs, loop, RunAction.Of(RunActionKind.ClaimReward, 0));
            Assert.Equal(RunPhase.CardReward, loop.Phase);
            int deck = player.Deck.Count;
            RunActionExecutor.Execute(rs, loop, RunAction.Of(RunActionKind.PickRewardCard, 0));
            Assert.Equal(deck + 1, player.Deck.Count, "the Hunt card joins the deck");
            Assert.Equal(RunPhase.Rewards, loop.Phase);
        }
        else
        {
            Assert.Equal(0, set.Rewards.Count);
        }
        RunActionExecutor.Execute(rs, loop, RunAction.Of(RunActionKind.ProceedRewards));
        Assert.Equal(RunPhase.Map, loop.Phase, "the second boss is next");
        Assert.Equal(rs.Acts.Count - 1, rs.CurrentActIndex);
        var points = new List<MapPoint>();
        RunLegalActionGenerator.GetLegalMapPoints(rs, points);
        int index = points.FindIndex(p => p.coord == second.coord);
        Assert.True(index >= 0, "the second boss is the legal destination");

        // Second (last) boss.
        RunActionExecutor.Execute(rs, loop, RunAction.Of(RunActionKind.Travel, index));
        WinCurrentCombat(rs, loop, withExtras ? new GoldReward(40, player) : null);
        Assert.Equal(RunPhase.Rewards, loop.Phase, "the last boss also shows its terminal rewards screen before the win");
        Assert.False(loop.Victory);
        set = Assert.NotNull(RunLegalActionGenerator.TopRewards(rs));
        if (v0113)
        {
            Assert.Equal(1, set.Rewards.Count);
            RunActionExecutor.Execute(rs, loop, RunAction.Of(RunActionKind.ClaimReward, 0));
        }
        else
        {
            Assert.Equal(0, set.Rewards.Count);
        }
        RunActionExecutor.Execute(rs, loop, RunAction.Of(RunActionKind.ProceedRewards));
        Assert.True(RoomStack.CurrentRoom(rs)!.IsVictoryRoom);
        Assert.Equal("THE_ARCHITECT", RoomStack.CurrentRoom(rs)!.ModelId);
        return (rs, loop, gold);
    }
}

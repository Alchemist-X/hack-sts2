using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Choice;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>Batch 4 of the v0.111.0 -> v0.113.0 port: the five new events and the changed event rules.</summary>
public static class Content_events_v0113Tests
{
    private sealed class FirstPicksAnswerer : IChoiceAnswerer
    {
        public int Prompts { get; private set; }

        public ChoiceAnswer Answer(ChoicePrompt prompt)
        {
            Prompts++;
            var picks = new int[prompt.MinSelect > 0 ? prompt.MinSelect : 1];
            for (int i = 0; i < picks.Length; i++)
            {
                picks[i] = i;
            }
            return new ChoiceAnswer(picks, false);
        }
    }

    private static RunState NewRun(ulong seed)
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 60, 80, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(seed), 0);
        player.PlayerRng = new PlayerRngSet(seed + 1);
        player.PlayerOdds = new PlayerOddsSet(player.PlayerRng, 0);
        player.RelicGrabBag = new RelicGrabBag(false);
        player.RelicGrabBag.Populate(rs, player, rs.Rng.UpFront);
        rs.SharedRelicGrabBag = new RelicGrabBag(true);
        rs.SharedRelicGrabBag.Populate(RelicGrabBag.SharedPoolRelics(rs), rs.Rng.UpFront);
        rs.Odds = new RunOddsSet(rs.Rng.UnknownMapPoint);
        foreach (var id in StartingDecks.Ironclad)
        {
            var card = new CardInstance(CardRegistry.Get(id), rs.AllocateCardInstanceId());
            card.AttachTo(player);
            player.Deck.Add(card);
        }
        player.Gold = 300;
        return rs;
    }

    private static T Begin<T>(RunState rs, T ev) where T : EventModel
    {
        ev.BeginEvent(rs, rs.Players[0], false);
        return ev;
    }

    public static void Test_EventsV0113_NewEventsAreVersionExclusive()
    {
        foreach (var type in new[] { typeof(MuseumOfTorture), typeof(ShrineOfTheWarlord), typeof(ThermaeNonupeipe), typeof(WaterfallOfObviousSecrets), typeof(WuppyInTrouble) })
        {
            Assert.True(GameVersions.IsIncluded(type, "0.113.0"), type.Name + " is a v0.113.0 event");
            Assert.False(GameVersions.IsIncluded(type, "0.111.0"), type.Name + " does not exist in v0.111.0");
        }
    }

    public static void Test_EventsV0113_MuseumOfTortureBreakOutCostsTenMaxHp()
    {
        var rs = NewRun(11UL);
        var player = rs.Players[0];
        var ev = Begin(rs, new MuseumOfTorture());
        Assert.True(MuseumOfTorture.OfferedRelicIds.Contains(ev.Relic!), "the offered relic is one of the three");
        ev.ChooseOption(rs, 0);
        Assert.Equal("MUSEUM_OF_TORTURE.pages.LOCKED.description", ev.Description);
        ev.ChooseOption(rs, 0);
        Assert.Equal(2, ev.CurrentOptions.Count, "TAKE and BREAK_OUT");
        ev.ChooseOption(rs, 1);
        Assert.Equal(70, player.MaxHp);
        Assert.True(ev.IsFinished);
    }

    public static void Test_EventsV0113_MuseumOfTortureTakeAddsOneCurse()
    {
        var rs = NewRun(12UL);
        var player = rs.Players[0];
        int deck = player.Deck.Count;
        var ev = Begin(rs, new MuseumOfTorture());
        ev.ChooseOption(rs, 0);
        ev.ChooseOption(rs, 0);
        ev.ChooseOption(rs, 0);
        Assert.Equal(deck + 1, player.Deck.Count);
        Assert.Equal(CardType.Curse, player.Deck[player.Deck.Count - 1].Type);
    }

    public static void Test_EventsV0113_ThermaeDrinkDamagesAndAddsThreeGuilty()
    {
        var rs = NewRun(13UL);
        var player = rs.Players[0];
        int deck = player.Deck.Count;
        var ev = Begin(rs, new ThermaeNonupeipe());
        Assert.NotNull(ev.DrinkRelicName);
        Assert.False(ev.DrinkRelicName == ThermaeNonupeipe.LoomingFruitId, "Looming Fruit is excluded");
        ev.ChooseOption(rs, 2);
        Assert.True(player.CurrentHp < 60, "Drink costs HP");
        Assert.True(player.Deck.Count >= deck + 3);
        Assert.Equal(3, player.Deck.Count(c => c.Id == ThermaeNonupeipe.GuiltyId));
    }

    public static void Test_EventsV0113_ThermaeBathsAndOasisSpendGold()
    {
        var rs = NewRun(14UL);
        var ev = Begin(rs, new ThermaeNonupeipe());
        ev.ChooseOption(rs, 0);
        Assert.Equal(300 - 88, rs.Players[0].Gold);
        var rs2 = NewRun(15UL);
        var ev2 = Begin(rs2, new ThermaeNonupeipe());
        ev2.ChooseOption(rs2, 1);
        Assert.Equal(0, rs2.Players[0].Gold);
    }

    public static void Test_EventsV0113_ThermaeIsAllowedNeedsGoldAndMissingHp()
    {
        var rs = NewRun(16UL);
        var player = rs.Players[0];
        player.Gold = 175;
        Assert.False(new ThermaeNonupeipe().IsAllowed(rs), "needs more than 175 gold");
        player.Gold = 176;
        Assert.True(new ThermaeNonupeipe().IsAllowed(rs), "60 / 80 HP is at most 75%");
    }

    public static void Test_EventsV0113_WaterfallNegotiateLocksBelowSeventyGold()
    {
        var rs = NewRun(17UL);
        rs.Players[0].Gold = 69;
        var ev = Begin(rs, new WaterfallOfObviousSecrets());
        ev.ChooseOption(rs, 0);
        Assert.Equal(3, ev.CurrentOptions.Count);
        Assert.False(ev.CurrentOptions[2].IsEnabled, "NEGOTIATE is locked below 70 gold");
    }

    public static void Test_EventsV0113_WaterfallNegotiateBuysOneRare()
    {
        var rs = NewRun(18UL);
        var player = rs.Players[0];
        int deck = player.Deck.Count;
        var ev = Begin(rs, new WaterfallOfObviousSecrets());
        ev.ChooseOption(rs, 0);
        ev.ChooseOption(rs, 2);
        Assert.Equal(300 - 70, player.Gold);
        Assert.Equal(deck + 1, player.Deck.Count);
        Assert.Equal(CardRarity.Rare, player.Deck[player.Deck.Count - 1].Rarity);
    }

    public static void Test_EventsV0113_WuppyCautiousLosesFivePercent()
    {
        var rs = NewRun(19UL);
        var player = rs.Players[0];
        var ev = Begin(rs, new WuppyInTrouble());
        Assert.Equal(3m, ev.HpLoss, "5% of 60 HP");
        ev.ChooseOption(rs, 1);
        Assert.Equal(57, player.CurrentHp);
        var wuppy = Assert.NotNull(player.GetRelic<Sts2Sim.Core.Relics.Wuppy>(), "BE_CAUTIOUS obtains the WUPPY relic");
        Assert.Equal(WuppyInTrouble.CautiousWuppyHp, wuppy.MaxHp);
        Assert.Equal(WuppyInTrouble.CautiousWuppyHp, wuppy.CurrentHp);
    }

    public static void Test_EventsV0113_WuppyHelpImmediatelyObtainsStrongWuppyAndInjury()
    {
        var rs = NewRun(22UL);
        var player = rs.Players[0];
        var ev = Begin(rs, new WuppyInTrouble());
        ev.ChooseOption(rs, 0);
        Assert.Equal(60, player.CurrentHp, "no HP cost");
        Assert.True(player.Deck.Any(c => c.Id == WuppyInTrouble.InjuryId));
        var wuppy = Assert.NotNull(player.GetRelic<Sts2Sim.Core.Relics.Wuppy>());
        Assert.Equal(WuppyInTrouble.ImmediateWuppyHp, wuppy.MaxHp);
        Assert.Equal(WuppyInTrouble.ImmediateWuppyHp, wuppy.CurrentHp);
        Assert.False(new WuppyInTrouble().IsAllowed(rs), "HasEventPet");
    }

    public static void Test_EventsV0113_ShrineTakeWingsAddsClumsy()
    {
        var rs = NewRun(20UL);
        var player = rs.Players[0];
        var ev = Begin(rs, new ShrineOfTheWarlord());
        ev.ChooseOption(rs, 2);
        Assert.True(player.Deck.Any(c => c.Id == ShrineOfTheWarlord.ClumsyId), "Clumsy is added");
    }

    public static void Test_EventsV0113_ZenWeaverAndScriptoriumNumbers()
    {
        Assert.Equal(25, ZenWeaver.BreathingTechniquesCost);
        Assert.Equal(1, ZenWeaver.BreathingTechniquesCards);
        Assert.Equal(120, WaterloggedScriptorium.PricklySpongeGold);
    }

    public static void Test_EventsV0113_DoorsLightAsksForOneUpgrade()
    {
        var rs = NewRun(21UL);
        var answerer = new FirstPicksAnswerer();
        rs.Choice.Answerer = answerer;
        var ev = (EventModel)EventRegistry.Create(DoorsOfLightAndDark.EventId);
        ev.BeginEvent(rs, rs.Players[0], false);
        ev.ChooseOption(rs, 0);
        Assert.Equal(1, answerer.Prompts, "Light prompts for one card");
        Assert.Equal(1, rs.Players[0].Deck.Count(c => c.IsUpgraded));
    }
}

using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// Port bugs found by replaying the user's two recorded v0.113.0 Fool runs decision by decision (G3, docs/fool-port-2026-11-14.md
/// "Replay of the recorded Fool runs"). Each test cites the game source (output/decompiled/v0.113.0/...).
/// </summary>
public static class FoolReplayTests
{
    private static RunState NewRun()
    {
        var player = new PlayerState(0, StartingDecks.IroncladCharacterId, 50, 80, 3);
        var run = RunState.CreateStandalone(player, new RunRngSet(4242UL), 0);
        player.PlayerRng = new PlayerRngSet(99UL);
        player.PlayerOdds = new PlayerOddsSet(player.PlayerRng, 0);
        player.RelicGrabBag = new RelicGrabBag(false);
        player.RelicGrabBag.Populate(run, player, run.Rng.UpFront);
        run.SharedRelicGrabBag = new RelicGrabBag(true);
        run.SharedRelicGrabBag.Populate(RelicGrabBag.SharedPoolRelics(run), run.Rng.UpFront);
        run.Odds = new RunOddsSet(run.Rng.UnknownMapPoint);
        return run;
    }

    private static int TreasureDrawsOnTake(string version)
    {
        using (GameVersions.Use(version))
        {
            var rs = NewRun();
            var room = new TreasureRoom(0);
            rs.CurrentRooms.Add(room);
            room.Enter(rs);
            room.OpenChest(rs);
            int before = rs.Rng.TreasureRoomRelics.Counter;
            room.TakeRelic(rs);
            return rs.Rng.TreasureRoomRelics.Counter - before;
        }
    }

    /// <summary>
    /// E7CN98EFUTH6 floor 10: the game's save had rng.treasure_room_relics at 2 after one treasure, the sim at 1, so the next
    /// chest rolled another rarity (PENDULUM vs PERMAFROST). Taking the relic runs TreasureRoomRelicSynchronizer.AwardRelics
    /// (Multiplayer.Game/TreasureRoomRelicSynchronizer.cs:317-382), whose StableShuffle of the unvoted indices (empty in single
    /// player) draws one NextUnsignedLong on v0.113.0 (Extensions/ListExtensions.cs:23) and nothing on v0.111.0.
    /// </summary>
    public static void Test_FoolReplay_TreasureTakeDrawsTheAwardShuffleOnV0113()
    {
        Assert.Equal(1, TreasureDrawsOnTake(GameVersions.V0113));
        Assert.Equal(0, TreasureDrawsOnTake(GameVersions.V0111));
    }
}

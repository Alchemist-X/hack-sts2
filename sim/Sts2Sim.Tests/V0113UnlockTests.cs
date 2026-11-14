using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;

namespace Sts2Sim.Tests;

// MODEL-01: the Fool joins ModelDb.AllCharacters (v0.113.0 Models/ModelDb.cs:130-138) and UnlockState.Characters when
// FOOL1_EPOCH is revealed (Unlocks/UnlockState.cs:52-55). Since the Fool skeleton (fool/skeleton) the Fool pools exist and a
// run with the Fool unlocked is accepted; since fool/int the default v0.113.0 profile has the Fool unlocked (UnlockProfile.DefaultFor; STS2_FOOL_LOCKED selects the old one).
public static class V0113UnlockTests
{
    private static readonly string[] FiveCharacters = { "IRONCLAD", "SILENT", "REGENT", "NECROBINDER", "DEFECT" };

    private static RunState NewRun(string seed, string character = StartingDecks.IroncladCharacterId, UnlockProfile? unlocks = null)
    {
        var player = new PlayerState(0, character, 80, 80, 3);
        // No profile named = the Fool-LOCKED All, explicitly (these tests pin the Fool-locked behaviour; the default became
        // the Fool-unlocked profile in fool/int).
        var rs = RunState.CreateStandalone(player, new RunRngSet(seed), 0, unlocks ?? UnlockProfile.All);
        player.PlayerRng = new PlayerRngSet(RngSeeds.PlayerSet(seed, 0));
        foreach (var id in StartingDecks.Ironclad)
        {
            var card = new CardInstance(CardRegistry.Get(id), rs.AllocateCardInstanceId());
            card.AttachTo(player);
            player.Deck.Add(card);
        }
        return rs;
    }

    private static string[] NeowKeys(RunState rs)
    {
        var ev = EventRegistry.Create(Neow.EventId);
        ev.BeginEvent(rs, rs.Players[0], false);
        return ev.CurrentOptions.Select(o => o.RelicId ?? o.TextKey).ToArray();
    }

    public static void Test_V0113Unlock_AllCharactersOrderPerVersion()
    {
        Assert.SequenceEqual(FiveCharacters.Append("FOOL"), CardPools.AllCharacterIdsFor(true), "v0.113.0 ModelDb.AllCharacters: Fool last");
        Assert.SequenceEqual(FiveCharacters, CardPools.AllCharacterIdsFor(false), "v0.111.0 ModelDb.AllCharacters");
        Assert.SequenceEqual(FiveCharacters, CardPools.AllCharacterIds, "AllCharacterIds stays v0.111.0 ModelDb.AllCharacters");
        Assert.True(CardPools.IsCharacterPoolPorted(CardPools.FoolCharacterId), "the Fool pool is modelled");
        Assert.True(ReferenceEquals(CardPools.Fool, CardPools.ForCharacter(CardPools.FoolCharacterId)));
        Assert.Throws<KeyNotFoundException>(() => CardPools.ForCharacter("NOBODY"));
    }

    public static void Test_V0113Unlock_DefaultProfileHasTheFoolLocked()
    {
        var all = UnlockProfile.All;
        Assert.False(all.FoolUnlocked, "default profile: Fool locked");
        Assert.Equal(57, all.EpochUnlockCount(), "All keeps the 57 v0.111.0 epochs (digest unchanged)");
        Assert.False(UnlockProfile.AllEpochIds.Contains(UnlockProfile.Fool1EpochId), "AllEpochIds stays Fool-free");
        Assert.SequenceEqual(FiveCharacters, all.CharactersFor(true));
        Assert.SequenceEqual(FiveCharacters, all.CharactersFor(false));
        Assert.SequenceEqual(FiveCharacters, all.Characters);
        Assert.Equal(5, all.CharacterCardPoolsFor(true).Count);
        Assert.Equal(12, all.CardPoolsFor(true).Count);
        Assert.Equal(UnlockProfile.All.Digest, new UnlockProfile(UnlockProfile.AllEpochIds, UnlockProfile.AllEncounterIds, UnlockProfile.AllNumberOfRuns).Digest);
    }

    public static void Test_V0113Unlock_FoolFlagIsExplicit()
    {
        Assert.True(UnlockProfile.IsValidEpoch(UnlockProfile.Fool1EpochId), "FOOL1_EPOCH is a valid v0.113.0 epoch");
        foreach (var id in new[] { "BLITZ_EPOCH", "DREAD_EPOCH", "FOOL2_EPOCH", "FOOL7_EPOCH" })
        {
            Assert.True(UnlockProfile.IsValidEpoch(id), id);
        }
        var withFool = UnlockProfile.All.WithFoolUnlocked(true);
        Assert.True(withFool.FoolUnlocked);
        Assert.Equal(58, withFool.EpochUnlockCount());
        Assert.SequenceEqual(FiveCharacters.Append("FOOL"), withFool.CharactersFor(true), "v0.113.0 UnlockState.Characters: Fool last");
        Assert.SequenceEqual(FiveCharacters, withFool.CharactersFor(false), "v0.111.0 has no Fool");
        Assert.SequenceEqual(CardPools.AllCharacterCardPoolsFor(true), withFool.CharacterCardPoolsFor(true), "six pools, the Fool's last");
        Assert.False(withFool.WithFoolUnlocked(false).FoolUnlocked);
        Assert.Equal(UnlockProfile.All.Digest, withFool.WithFoolUnlocked(false).Digest);
        Assert.True(UnlockProfile.AllIncludingFool.FoolUnlocked, "the game's UnlockState.all includes the Fool");
        Assert.Equal(66, UnlockProfile.AllIncludingFool.EpochUnlockCount(), "v0.113.0 EpochModel.AllEpochIds has 66 epochs");
        // Silent1 locked: the Fool still comes after Defect (order of ModelDb.AllCharacters).
        var noSilent = new UnlockProfile(withFool.UnlockedEpochIds().Where(e => e != UnlockProfile.Silent1EpochId), UnlockProfile.AllEncounterIds, 5);
        Assert.SequenceEqual(new[] { "IRONCLAD", "REGENT", "NECROBINDER", "DEFECT", "FOOL" }, noSilent.CharactersFor(true));
    }

    public static void Test_V0113Unlock_RunWithTheFoolUnlockedIsAccepted()
    {
        var config = new RunConfig("FOOLRUN", CardPools.SilentCharacterId, 10) { Unlocks = UnlockProfile.AllIncludingFool, GameVersion = "0.113.0" };
        var rs = RunLoop.CreateForNewRun(config);
        Assert.True(rs.Unlocks.FoolUnlocked);
        Assert.Equal(6, rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).Count);
        var player = new PlayerState(0, CardPools.SilentCharacterId, 70, 70, 3);
        Assert.True(RunState.CreateForNewRun(player, Array.Empty<ActModel>(), 0, "FOOLRUN", UnlockProfile.AllIncludingFool).Unlocks.FoolUnlocked);
        // The default profile and a v0.111.0 run (no Fool epoch there) still start.
        Assert.True(RunLoop.CreateForNewRun(config with { Unlocks = UnlockProfile.All }).Players.Count == 1);
        Assert.True(RunLoop.CreateForNewRun(config with { GameVersion = "0.111.0" }).Players.Count == 1);
    }

    public static void Test_V0113Unlock_KaleidoscopeNeedsSixPoolsAtNeow()
    {
        var rs = NewRun("KALEIDO");
        Assert.True(rs.IsV0113);
        var kaleidoscope = RelicRegistry.Create(Kaleidoscope.RelicId);
        Assert.False(kaleidoscope.IsAllowedAtNeow(rs, rs.Players[0]), "v0.113.0 Kaleidoscope.cs:120: 5 unlocked pools != 6 characters");
        for (int i = 0; i < 300; i++)
        {
            Assert.False(NeowKeys(NewRun("KALEIDO" + i)).Contains(Kaleidoscope.RelicId), "v0.113.0 Neow never offers Kaleidoscope with the Fool locked (seed " + i + ")");
        }
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113Unlock_KaleidoscopeOfferedOnV0111()
    {
        var rs = NewRun("KALEIDO");
        Assert.False(rs.IsV0113);
        Assert.True(RelicRegistry.Create(Kaleidoscope.RelicId).IsAllowedAtNeow(rs, rs.Players[0]), "v0.111.0: 5 unlocked pools == 5 characters");
        bool offered = false;
        for (int i = 0; i < 300 && !offered; i++)
        {
            offered = NeowKeys(NewRun("KALEIDO" + i)).Contains(Kaleidoscope.RelicId);
        }
        Assert.True(offered, "v0.111.0 Neow offers Kaleidoscope on some seed");
    }

    public static void Test_V0113Unlock_OrobasAndPhilosophersSeeTheSameCharactersWithTheFoolLocked()
    {
        var rs = NewRun("OROBASU", CardPools.SilentCharacterId);
        Assert.SequenceEqual(new[] { "IRONCLAD", "REGENT", "NECROBINDER", "DEFECT" },
            rs.Unlocks.CharactersFor(rs.IsV0113).Where(c => c != CardPools.SilentCharacterId), "Orobas Sea Glass draw list (v0.113.0 Orobas.cs:226)");
        var ev = EventRegistry.Create("OROBAS");
        ev.BeginEvent(rs, rs.Players[0], false);
        Assert.Equal(3, ev.CurrentOptions.Count);
        Assert.True(EventRegistry.Create(ColorfulPhilosophers.EventId).IsAllowed(rs));
        // IsAllowed does not count the Fool pool (v0.113.0 ColorfulPhilosophers.cs:110).
        var fool = NewRun("PHILO", CardPools.SilentCharacterId, UnlockProfile.All.WithFoolUnlocked(true));
        Assert.True(EventRegistry.Create(ColorfulPhilosophers.EventId).IsAllowed(fool));
    }
}

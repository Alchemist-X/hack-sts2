using System.Text.Json.Nodes;
using Sts2Sim.Core.Registry;
using Sts2Sim.Diff.Run;

namespace Sts2Sim.Tests;

// Seed-only parity of real v0.113.0 recordings (sim/Sts2Sim.Diff/Run/RecordingParity.cs, CLI `Sts2Sim.Diff parity`).
// Recordings are never committed: STS2SIM_V0113_RECORDINGS names a directory holding recorder session folders (the
// first part of each session; `-partN` siblings are joined). Without it the recording tests print SKIP and pass.
// First data (2026-11-14, Fool A0 62HT28MSUWTR win, 7 parts; Fool A1 E7CN98EFUTH6 at Neow): every item on the v0.113.0
// rules IDENTICAL or NOT_COMPARABLE, and the same seeds on the v0.111.0 rules give other maps / rooms / bags.
public static class RecordingParityTests
{
    public const string EnvVar = "STS2SIM_V0113_RECORDINGS";

    private static IReadOnlyList<string> Sessions()
    {
        string? root = Environment.GetEnvironmentVariable(EnvVar);
        if (string.IsNullOrEmpty(root) || !Directory.Exists(root))
        {
            return Array.Empty<string>();
        }
        return Directory.EnumerateDirectories(root)
            .Where(d => !Path.GetFileName(d).Contains("-part", StringComparison.Ordinal))
            .Where(d => File.Exists(Path.Combine(d, "manifest.json"))
                && JsonNode.Parse(File.ReadAllText(Path.Combine(d, "manifest.json")))?["game"]?["version"]?.GetValue<string>() == "v0.113.0")
            .OrderBy(d => d, StringComparer.Ordinal)
            .ToList();
    }

    public static void Test_RecordingParity_V0113RulesReproduceTheRecordedSeedPieces()
    {
        var sessions = Sessions();
        if (sessions.Count == 0)
        {
            Console.WriteLine($"SKIP RecordingParity: {EnvVar} is not set or holds no v0.113.0 session");
            return;
        }
        foreach (var dir in sessions)
        {
            var session = RecordingParity.Load(dir);
            var items = RecordingParity.CheckAll(session, new[] { GameVersions.V0113 });
            var different = items.Where(i => i.Verdict == RecordingParity.Different).ToList();
            Assert.True(different.Count == 0, $"{Path.GetFileName(dir)}: {different.Count} DIFFERENT, first: {different.FirstOrDefault()}");
            Assert.True(items.Any(i => i.Section == "map" && i.Verdict == RecordingParity.Identical), $"{Path.GetFileName(dir)}: no act map compared");
            Assert.True(items.Any(i => i.Section == "relic_bags" && i.Verdict == RecordingParity.Identical), $"{Path.GetFileName(dir)}: no grab bag compared");
            Console.WriteLine($"  RecordingParity {Path.GetFileName(dir)}: {items.Count(i => i.Verdict == RecordingParity.Identical)} identical, "
                + $"{items.Count(i => i.Verdict == RecordingParity.NotComparable)} not comparable");
        }
    }

    public static void Test_RecordingParity_V0111RulesGiveAnotherMap()
    {
        // Negative control: the check has teeth only if the v0.113.0 changes matter for these seeds.
        var sessions = Sessions();
        if (sessions.Count == 0)
        {
            Console.WriteLine($"SKIP RecordingParity: {EnvVar} is not set or holds no v0.113.0 session");
            return;
        }
        foreach (var dir in sessions)
        {
            var items = RecordingParity.CheckRunStart(RecordingParity.Load(dir), GameVersions.V0111);
            var act1 = items.Single(i => i.Section == "map" && i.What.StartsWith("act 1 map", StringComparison.Ordinal));
            Assert.Equal(RecordingParity.Different, act1.Verdict, $"{Path.GetFileName(dir)}: the v0.111.0 act 1 map should differ from the recording");
            Assert.True(items.Any(i => i.What == "up_front counter after run start" && i.Verdict == RecordingParity.Different), $"{Path.GetFileName(dir)}: v0.111.0 up_front counter");
        }
    }

    public static void Test_RecordingParity_RecordedIntentLabels()
    {
        Assert.Equal("Attack 3x2", RecordingParity.RenderRecordedIntent(JsonNode.Parse("{\"type\":\"Attack\",\"label\":\"3×2\"}")));
        Assert.Equal("Attack 14x1", RecordingParity.RenderRecordedIntent(JsonNode.Parse("{\"type\":\"Attack\",\"label\":\"14\"}")));
        Assert.Equal("Debuff", RecordingParity.RenderRecordedIntent(JsonNode.Parse("{\"type\":\"Debuff\",\"label\":\"\"}")));
    }

    public static void Test_RecordingParity_ProxySaveLocksTheProxyPotionPoolWithTheCharacters()
    {
        string save = """
            {"players":[{"character_id":"CHARACTER.FOOL","deck":[{"id":"CARD.FOOLISH_SHOT"},{"id":"CARD.NOT_A_PORTED_CARD"},{"id":"CARD.STRIKE_IRONCLAD"}],
             "relics":[{"id":"RELIC.SONG_BOW"},{"id":"RELIC.WHISPERING_EARRING"},{"id":"RELIC.ANCHOR"}],"potions":[],
             "unlock_state":{"unlocked_epochs":["FOOL1_EPOCH","IRONCLAD4_EPOCH"]}}]}
            """;
        var proxied = JsonNode.Parse(RecordingParity.ProxySave(save, out var dropped))!["players"]![0]!;
        Assert.Equal("CHARACTER." + RecordingParity.ProxyCharacter, proxied["character_id"]!.GetValue<string>());
        // Ported cards stay in the proxy deck whatever their pool (FOOLISH_SHOT is ported since the Fool kernel, fool/kernel 846eeb1);
        // only unregistered or UnportedCardDef cards are dropped.
        Assert.SequenceEqual(new[] { "CARD.FOOLISH_SHOT", "CARD.STRIKE_IRONCLAD" }, proxied["deck"]!.AsArray().Select(c => c!["id"]!.GetValue<string>()));
        Assert.True(dropped.Contains("card NOT_A_PORTED_CARD"), string.Join(",", dropped));
        Assert.SequenceEqual(new[] { "RELIC.ANCHOR" }, proxied["relics"]!.AsArray().Select(c => c!["id"]!.GetValue<string>()));
        Assert.SequenceEqual(new[] { "FOOL1_EPOCH" }, proxied["unlock_state"]!["unlocked_epochs"]!.AsArray().Select(c => c!.GetValue<string>()));
        Assert.True(dropped.Contains("character FOOL"), string.Join(",", dropped));
        // With the Fool potion epoch revealed the proxy keeps its own (the potion rows are then reported NOT_COMPARABLE).
        var kept = JsonNode.Parse(RecordingParity.ProxySave(save.Replace("\"FOOL1_EPOCH\"", "\"FOOL4_EPOCH\""), out _))!["players"]![0]!;
        Assert.True(kept["unlock_state"]!["unlocked_epochs"]!.AsArray().Any(e => e!.GetValue<string>() == "IRONCLAD4_EPOCH"));
    }
}

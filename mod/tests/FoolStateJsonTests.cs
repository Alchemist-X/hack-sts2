using System.Collections.Generic;
using System.Text.Json.Nodes;
using Sts2Recorder.Core;
using Xunit;

namespace Sts2Recorder.Core.Tests;

/// <summary>Recorder 0.4.2 Fool state shapes (docs/design.md "Fool state").</summary>
public class FoolStateJsonTests
{
    [Fact]
    public void ArrowsCountsStatusesAndHostOnlyForAway()
    {
        var json = FoolStateJson.BuildArrows(new List<FoolStateJson.Slot>
        {
            new(FoolStateJson.Retrieved, null),
            new(FoolStateJson.Away, 3),
            new(FoolStateJson.Destroyed, null),
            new(FoolStateJson.Away, null), // host not found: no in_combat_id
            new(FoolStateJson.Retrieved, 7), // a stale host on a retrieved slot is not written
        });
        Assert.Equal(5, (int)json["slots"]!);
        Assert.Equal(2, (int)json["retrieved"]!);
        Assert.Equal(2, (int)json["away"]!);
        Assert.Equal(1, (int)json["destroyed"]!);
        var list = json["list"]!.AsArray();
        Assert.Equal(5, list.Count);
        Assert.Equal(1, (int)list[1]!["index"]!);
        Assert.Equal("Away", (string)list[1]!["status"]!);
        Assert.Equal(3L, (long)list[1]!["in_combat_id"]!);
        Assert.False(list[0]!.AsObject().ContainsKey("in_combat_id"));
        Assert.False(list[3]!.AsObject().ContainsKey("in_combat_id"));
        Assert.False(list[4]!.AsObject().ContainsKey("in_combat_id"));
    }

    [Fact]
    public void EmptyArrowList()
    {
        var json = FoolStateJson.BuildArrows(new List<FoolStateJson.Slot>());
        Assert.Equal(0, (int)json["slots"]!);
        Assert.Empty(json["list"]!.AsArray());
    }

    [Fact]
    public void MelodyCountsLitSymbols()
    {
        var json = FoolStateJson.BuildMelody(true, false, true);
        Assert.True((bool)json["wah"]!);
        Assert.False((bool)json["cho"]!);
        Assert.True((bool)json["ki"]!);
        Assert.Equal(2, (int)json["count"]!);
        Assert.Equal(0, (int)FoolStateJson.BuildMelody(false, false, false)["count"]!);
    }

    [Fact]
    public void ImpaledKeepsImpaleOrder()
    {
        var json = FoolStateJson.BuildImpaled(new List<int> { 2, 0 }, 1);
        Assert.Equal(2, (int)json["arrows"]!);
        Assert.Equal(new[] { 2, 0 }, new[] { (int)json["slots"]![0]!, (int)json["slots"]![1]! });
        Assert.Equal(1, (int)json["hit_counter"]!);
    }

    [Theory]
    [InlineData("Away", "Retrieved", "arrow_retrieved")]
    [InlineData("Away", "Destroyed", "arrow_destroyed")]
    [InlineData("Retrieved", "Destroyed", "arrow_destroyed")]
    [InlineData("Retrieved", "Away", null)] // a shot: the combat-history arrow_shot entry
    [InlineData("Away", "Away", null)]
    [InlineData("Destroyed", "Destroyed", null)]
    public void TransitionEntries(string from, string to, string? expected)
    {
        Assert.Equal(expected, FoolStateJson.TransitionEntry(from, to));
    }

    [Fact]
    public void TagsInEnumOrderWithoutNoneOrDuplicates()
    {
        // CardTag: None 0, Strike 1, ..., Wah 6, Cho 7, Ki 8, Shoot 9
        var tags = FoolStateJson.Tags(new[] { (9, "Shoot"), (0, "None"), (8, "Ki"), (9, "Shoot") });
        Assert.Equal("[\"Ki\",\"Shoot\"]", tags.ToJsonString());
        Assert.Equal("[]", FoolStateJson.Tags(new (int, string)[0]).ToJsonString());
    }
}

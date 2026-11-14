namespace Sts2Sim.Core.Run;

// NEW in v0.113.0 (shared event, ModelDb.AllSharedEvents): output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Events/
// MuseumOfTorture.cs. Only in the second act (IsAllowed: CurrentActIndex == 1). CalculateVars draws the offered relic
// (Obsidian Vice / Thumbscrew / Tormentous Collar) on the event Rng; CONTINUE -> LOCKED page -> DISPLAY page with TAKE
// (relic + one random modifier-generatable curse on PlayerRng.NonCombatGeneration) or BREAK_OUT (lose 10 max HP).
[VersionExclusive("0.113.0")]
public sealed class MuseumOfTorture : EventModel
{
    public const string EventId = "MUSEUM_OF_TORTURE";

    public const int MaxHp = 10;

    public static readonly IReadOnlyList<string> OfferedRelicIds = new[] { "OBSIDIAN_VICE", "THUMBSCREW", "TORMENTOUS_COLLAR" };

    private string? _offeredRelicId;

    public override string Id => EventId;

    /// <summary>The relic shown on the DISPLAY page ({Relic} in its text).</summary>
    public string? Relic => _offeredRelicId;

    public override bool IsAllowed(RunState rs) => rs.CurrentActIndex == 1;

    public override void CalculateVars(RunState rs)
    {
        _offeredRelicId = EventKit3456.RngOf(this).NextItem(OfferedRelicIds);
    }

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs) => new[]
    {
        new EventOption("MUSEUM_OF_TORTURE.pages.INITIAL.options.CONTINUE", EnterMuseum)
    };

    private void EnterMuseum(RunState rs)
    {
        SetEventState("MUSEUM_OF_TORTURE.pages.LOCKED.description", new[]
        {
            new EventOption("MUSEUM_OF_TORTURE.pages.LOCKED.options.CONTINUE", ViewDisplay)
        });
    }

    private void ViewDisplay(RunState rs)
    {
        SetEventState("MUSEUM_OF_TORTURE.pages.DISPLAY.description", new[]
        {
            new EventOption("MUSEUM_OF_TORTURE.pages.DISPLAY.options.TAKE", TakeRelic),
            new EventOption("MUSEUM_OF_TORTURE.pages.DISPLAY.options.BREAK_OUT", BreakOut)
        });
    }

    private void TakeRelic(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        EventsV0113Support.ObtainRelic(rs, _offeredRelicId ?? throw new InvalidOperationException("MuseumOfTorture: no offered relic."), owner);
        var curses = CardPools.Curse.GetUnlockedCards(rs.Unlocks, CardPools.MultiplayerConstraintFor(rs))
            .Where(c => c.CanBeGeneratedByModifiers)
            .OrderBy(c => c.Id, StringComparer.Ordinal)
            .ToList();
        var curse = EventsV0113Support.NonCombatGeneration(rs, owner, this).NextItem((IReadOnlyList<CardDef>)curses);
        if (curse != null)
        {
            CardPileCmd.Add(rs, CardFactory.CreateRunCard(rs, curse, owner), PileType.Deck);
        }
        SetEventFinished("MUSEUM_OF_TORTURE.pages.TAKE.description");
    }

    private void BreakOut(RunState rs)
    {
        EventKit3456.LoseMaxHp(rs, EventKit3456.OwnerOf(this), MaxHp);
        SetEventFinished("MUSEUM_OF_TORTURE.pages.BREAK_OUT.description");
    }

    protected override void WriteEventFields(CanonicalWriter w)
    {
        w.WriteString(_offeredRelicId);
    }
}

namespace Sts2Sim.Core.Run;

public sealed class TheArchitect : EventModel
{
    public const string EventId = "THE_ARCHITECT";

    public const string EmptyDescription = "PROCEED.description";

    public const string DialogueDroppedSite = "TheArchitect: dialogue pages (Models.Events/TheArchitect.cs:1042-1064) collapsed into the single PROCEED option";

    // v0.113.0 Models.Events/TheArchitect.cs:258-259, :1025-1026: the end-of-run attack VFX shuffle and DivideWildly split now
    // draw from Rng.Chaotic instead of the event rng; both are presentation after the run is won, which the sim collapses
    // into PROCEED, so no sim change. Fool dialogue / FoolPronounGuess are text only.
    public override string Id => EventId;

    public override EventLayoutType LayoutType => EventLayoutType.Combat;

    public bool RunWon { get; private set; }

    protected override void SetInitialEventState(RunState rs, bool isPreFinished)
    {
        SetEventState(EmptyDescription, GenerateInitialOptionsWrapper(rs));
    }

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs)
    {
        return new[] { new EventOption("PROCEED", WinRun, disableOnChosen: false).ThatWontSaveToChoiceHistory() };
    }

    private void WinRun(RunState rs)
    {
        RunWon = true;
        SetEventState(EmptyDescription, Array.Empty<EventOption>());
    }

    protected override void WriteEventFields(CanonicalWriter w)
    {
        w.WriteBool(RunWon);
    }
}

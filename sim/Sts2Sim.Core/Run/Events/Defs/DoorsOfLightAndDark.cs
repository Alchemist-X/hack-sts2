namespace Sts2Sim.Core.Run;

public sealed class DoorsOfLightAndDark : EventModel
{
    public const string EventId = "DOORS_OF_LIGHT_AND_DARK";

    public override string Id => EventId;

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs) => new[]
    {
        new EventOption("DOORS_OF_LIGHT_AND_DARK.pages.INITIAL.options.LIGHT", Light),
        new EventOption("DOORS_OF_LIGHT_AND_DARK.pages.INITIAL.options.DARK", Dark)
    };

    // v0.113.0 DoorsOfLightAndDark.cs Light: the player picks one card to upgrade (was 2 random upgradable cards on
    // the event Rng); the CardsVar(2) is gone.
    private void Light(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        var picked = EventKit3456.FromDeckForUpgrade(rs, owner, new CardSelectorPrefs(CardSelectorPrefs.UpgradeSelectionPrompt, 1), "DoorsOfLightAndDark.Light", Id);
        var card = picked.FirstOrDefault();
        if (card != null)
        {
            CardCmd.Upgrade(null, card);
        }
        SetEventFinished("DOORS_OF_LIGHT_AND_DARK.pages.LIGHT.description");
    }

    private void Dark(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        var cards = EventKit3456.FromDeckForRemoval(rs, owner, new CardSelectorPrefs(CardSelectorPrefs.RemoveSelectionPrompt, 1), "DoorsOfLightAndDark.Dark", Id);
        CardPileCmd.RemoveFromDeck(rs, cards);
        SetEventFinished("DOORS_OF_LIGHT_AND_DARK.pages.DARK.description");
    }
}

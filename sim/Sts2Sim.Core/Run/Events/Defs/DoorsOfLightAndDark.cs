namespace Sts2Sim.Core.Run;

public sealed class DoorsOfLightAndDark : EventModel
{
    public const string EventId = "DOORS_OF_LIGHT_AND_DARK";

    /// <summary>v0.111.0 CardsVar(2) (Models.Events/DoorsOfLightAndDark.cs:112): Light upgrades this many random cards.
    /// Also the {Cards} the v0.111.0 LIGHT button names (EventOptionVars, v0.111.0 table).</summary>
    public const int Cards = 2;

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
        if (!rs.IsV0113)
        {
            // v0.111.0 Models.Events/DoorsOfLightAndDark.cs:123-131: Cards (2) random upgradable cards, event Rng
            var upgradable = owner.Deck.Where(c => c.IsUpgradable).ToList();
            var randomPicks = upgradable.StableShuffle(EventKit3456.RngOf(this), CardPileCmd.CompareForShuffle).Take(Cards).ToList();
            for (int i = 0; i < randomPicks.Count; i++)
            {
                CardCmd.Upgrade(null, randomPicks[i]);
            }
            SetEventFinished("DOORS_OF_LIGHT_AND_DARK.pages.LIGHT.description");
            return;
        }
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

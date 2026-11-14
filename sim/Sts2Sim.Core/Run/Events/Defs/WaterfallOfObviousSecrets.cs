namespace Sts2Sim.Core.Run;

// NEW in v0.113.0 (Underdocks event list): output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Events/
// WaterfallOfObviousSecrets.cs. ENTER -> page with BE_NICE (Dingy Dagger), BEAT_UP (a relic whose rarity rolls on the event
// Rng, then 2 Guilty) and NEGOTIATE (70 gold: one Rare of the character's pool, uniform odds, no upgrade roll; locked
// below 70 gold).
[VersionExclusive("0.113.0")]
public sealed class WaterfallOfObviousSecrets : EventModel
{
    public const string EventId = "WATERFALL_OF_OBVIOUS_SECRETS";

    public const int NegotiateCostKey = 70;

    public const int BeatUpCurseCount = 2;

    public const string DingyDaggerId = "DINGY_DAGGER";

    public const string GuiltyId = "GUILTY";

    public override string Id => EventId;

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs) => new[]
    {
        new EventOption("WATERFALL_OF_OBVIOUS_SECRETS.pages.INITIAL.options.ENTER", EnterWaterfall)
    };

    private void EnterWaterfall(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        var negotiate = owner.Gold >= NegotiateCostKey
            ? new EventOption("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.options.NEGOTIATE", Negotiate)
            : new EventOption("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.options.NEGOTIATE_LOCKED", null);
        SetEventState("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.description", new[]
        {
            new EventOption("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.options.BE_NICE", BeNice),
            new EventOption("WATERFALL_OF_OBVIOUS_SECRETS.pages.ENTER.options.BEAT_UP", BeatUp),
            negotiate
        });
    }

    private void BeNice(RunState rs)
    {
        Events121Support.AddCardToDeck(rs, DingyDaggerId, EventKit3456.OwnerOf(this));
        SetEventFinished("WATERFALL_OF_OBVIOUS_SECRETS.pages.BE_NICE.description");
    }

    private void BeatUp(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        RelicCmd.Obtain(rs, RelicFactory.PullNextRelicFromFront(rs, owner, EventKit3456.RngOf(this)), owner);
        if (CardRegistry.TryGet(GuiltyId, out var guilty))
        {
            CardPileCmd.AddCursesToDeck(rs, Enumerable.Repeat(guilty, BeatUpCurseCount).ToList(), owner);
        }
        SetEventFinished("WATERFALL_OF_OBVIOUS_SECRETS.pages.BEAT_UP.description");
    }

    private void Negotiate(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        PlayerCmd.LoseGold(rs, NegotiateCostKey, owner);
        var options = new CardCreationOptions(new[] { CardPools.ForCharacter(owner.CharacterId) }, CardCreationSource.Other, CardRarityOddsType.Uniform, c => c.Rarity == CardRarity.Rare)
            .WithFlags(CardCreationFlags.NoUpgradeRoll);
        var card = CardFactory.CreateForReward(rs, owner, 1, options).FirstOrDefault()?.Card;
        if (card != null)
        {
            CardPileCmd.Add(rs, card, PileType.Deck);
        }
        SetEventFinished("WATERFALL_OF_OBVIOUS_SECRETS.pages.NEGOTIATE.description");
    }
}

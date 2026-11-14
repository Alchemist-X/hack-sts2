namespace Sts2Sim.Core.Run;

// NEW in v0.113.0 (Glory event list): output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Events/ThermaeNonupeipe.cs.
// Allowed when every player has more than 175 gold and at most 75% HP, and the act's ancient is not Nonupeipe.
// CalculateVars draws DrinkRelic on the event Rng from Nonupeipe.AllPossibleOptions (its 9-relic pool + Beautiful Bracelet)
// minus Looming Fruit. THERMAL_BATHS: lose 88 gold, Bath Towel. PRIVATE_OASIS: lose all gold, Bath Robes. DRINK_WATERS:
// 31 unblockable unpowered damage, 3 Guilty, DrinkRelic.
[VersionExclusive("0.113.0")]
public sealed class ThermaeNonupeipe : EventModel
{
    public const string EventId = "THERMAE_NONUPEIPE";

    public const int ThermalBathsCost = 88;

    public const decimal DrinkHpLoss = 31m;

    public const int DrinkGuiltyCount = 3;

    public const int MinGoldExclusive = 175;

    public const decimal MaxHpFraction = 0.75m;

    public const string BathTowelId = "BATH_TOWEL";

    public const string BathRobesId = "BATH_ROBES";

    public const string GuiltyId = "GUILTY";

    public const string LoomingFruitId = "LOOMING_FRUIT";

    private string? _drinkRelicId;

    public override string Id => EventId;

    // Option-text vars (v0.113.0 Models.Events/ThermaeNonupeipe.cs:350-351, 383-384: the relics' event descriptions;
    // the sim names the relic).
    public static string BathTowelDescription => BathTowelId;

    public static string BathRobesDescription => BathRobesId;

    /// <summary>The relic DRINK_WATERS gives ({DrinkRelicName} in its text).</summary>
    public string? DrinkRelicName => _drinkRelicId;

    public override bool IsAllowed(RunState rs)
    {
        if (rs.Players.All(p => p.Gold > MinGoldExclusive && p.CurrentHp <= p.MaxHp * MaxHpFraction))
        {
            return !string.Equals(EventsV0113Support.CurrentAncientId(rs), Nonupeipe.EventId, StringComparison.Ordinal);
        }
        return false;
    }

    public override void CalculateVars(RunState rs)
    {
        // Nonupeipe.AllPossibleOptions = OptionPool then BeautifulBracelet (Models.Events/Nonupeipe.cs:32-49).
        var items = Nonupeipe.OptionPoolIds.Append(Nonupeipe.BeautifulBraceletId)
            .Where(id => !string.Equals(id, LoomingFruitId, StringComparison.Ordinal))
            .ToList();
        _drinkRelicId = EventKit3456.RngOf(this).NextItem((IReadOnlyList<string>)items);
    }

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs) => new[]
    {
        new EventOption("THERMAE_NONUPEIPE.pages.INITIAL.options.THERMAL_BATHS", ThermalBaths),
        new EventOption("THERMAE_NONUPEIPE.pages.INITIAL.options.PRIVATE_OASIS", PrivateOasis),
        new EventOption("THERMAE_NONUPEIPE.pages.INITIAL.options.DRINK_WATERS", DrinkWaters)
    };

    private void ThermalBaths(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        PlayerCmd.LoseGold(rs, ThermalBathsCost, owner);
        EventsV0113Support.ObtainRelic(rs, BathTowelId, owner);
        SetEventFinished("THERMAE_NONUPEIPE.pages.THERMAL_BATHS.description");
    }

    private void PrivateOasis(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        PlayerCmd.LoseGold(rs, owner.Gold, owner);
        EventsV0113Support.ObtainRelic(rs, BathRobesId, owner);
        SetEventFinished("THERMAE_NONUPEIPE.pages.PRIVATE_OASIS.description");
    }

    private void DrinkWaters(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        Events121Support.Damage(rs, owner, DrinkHpLoss, Events121Support.HpLossProps);
        if (CardRegistry.TryGet(GuiltyId, out var guilty))
        {
            CardPileCmd.AddCursesToDeck(rs, Enumerable.Repeat(guilty, DrinkGuiltyCount).ToList(), owner);
        }
        EventsV0113Support.ObtainRelic(rs, _drinkRelicId ?? throw new InvalidOperationException("ThermaeNonupeipe: no drink relic."), owner);
        SetEventFinished("THERMAE_NONUPEIPE.pages.DRINK_WATERS.description");
    }

    protected override void WriteEventFields(CanonicalWriter w)
    {
        w.WriteString(_drinkRelicId);
    }
}

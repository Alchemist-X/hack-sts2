namespace Sts2Sim.Core.Run;

// NEW in v0.113.0 (Glory event list): output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Events/ShrineOfTheWarlord.cs.
// Not allowed when the act's ancient is Tanx. TAKE_WEAPON adds Mighty Weapon, TAKE_SHIELD adds Mighty Shield, TAKE_WINGS
// adds the curse Clumsy then obtains Mighty Wings.
[VersionExclusive("0.113.0")]
public sealed class ShrineOfTheWarlord : EventModel
{
    public const string EventId = "SHRINE_OF_THE_WARLORD";

    public const string MightyWeaponId = "MIGHTY_WEAPON";

    public const string MightyShieldId = "MIGHTY_SHIELD";

    public const string MightyWingsId = "MIGHTY_WINGS";

    public const string ClumsyId = "CLUMSY";

    public override string Id => EventId;

    // Option-text vars (v0.113.0 Models.Events/ShrineOfTheWarlord.cs:243-248 StringVars = the card / relic titles).
    public static string WeaponTitle => MightyWeaponId;

    public static string ShieldTitle => MightyShieldId;

    public static string WingsTitle => MightyWingsId;

    public override bool IsAllowed(RunState rs) => !string.Equals(EventsV0113Support.CurrentAncientId(rs), Tanx.EventId, StringComparison.Ordinal);

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs) => new[]
    {
        new EventOption("SHRINE_OF_THE_WARLORD.pages.INITIAL.options.TAKE_WEAPON", TakeWeapon),
        new EventOption("SHRINE_OF_THE_WARLORD.pages.INITIAL.options.TAKE_SHIELD", TakeShield),
        new EventOption("SHRINE_OF_THE_WARLORD.pages.INITIAL.options.TAKE_WINGS", TakeWings)
    };

    private void TakeWeapon(RunState rs)
    {
        Events121Support.AddCardToDeck(rs, MightyWeaponId, EventKit3456.OwnerOf(this));
        SetEventFinished("SHRINE_OF_THE_WARLORD.pages.TAKE_WEAPON.description");
    }

    private void TakeShield(RunState rs)
    {
        Events121Support.AddCardToDeck(rs, MightyShieldId, EventKit3456.OwnerOf(this));
        SetEventFinished("SHRINE_OF_THE_WARLORD.pages.TAKE_SHIELD.description");
    }

    private void TakeWings(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        Events121Support.AddCurseToDeck(rs, ClumsyId, owner);
        EventsV0113Support.ObtainRelic(rs, MightyWingsId, owner);
        SetEventFinished("SHRINE_OF_THE_WARLORD.pages.TAKE_WINGS.description");
    }
}

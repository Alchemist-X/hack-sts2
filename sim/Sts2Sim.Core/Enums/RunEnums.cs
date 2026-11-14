namespace Sts2Sim.Core;

public enum RoomType
{
    Unassigned,
    Monster,
    Elite,
    Boss,
    Treasure,
    Shop,
    Event,
    RestSite,
    Map
}

public enum MapPointType
{
    Unassigned,
    Unknown,
    Shop,
    Treasure,
    RestSite,
    Monster,
    Elite,
    Boss,
    Ancient
}

public enum RewardType
{
    None,
    Card,
    Gold,
    Potion,
    Relic,
    RemoveCard,
    SpecialCard,
    // v0.113.0 Rewards/RewardType.cs:11 inserts UpgradeCard before SpecialCard; the sim appends it (ids are encoder vocabulary).
    // Only Blitz (Models.Blitz/BlitzRunModel.cs, Hook.TryReplaceDefaultRoomRewards) creates it: no Standard reward uses it.
    UpgradeCard
}

public enum GoldLossType
{
    None,
    Spent,
    Lost,
    Stolen
}

public enum CardRarityOddsType
{
    None,
    RegularEncounter,
    EliteEncounter,
    BossEncounter,
    Shop,
    Uniform,
    // v0.113.0 Runs/CardRarityOddsType.cs:11-12 (Blitz mode only; Odds/CardRarityOdds.cs:159-172 base odds not ported).
    Blitz,
    BlitzNeow
}

public enum EncounterTag
{
    None,
    Burrower,
    Chomper,
    Nibbit,
    Shrinker,
    Slimes,
    Thieves,
    Workers,
    Crawler,
    Mushroom,
    Knights,
    Scrolls,
    Seapunk,
    Slugs,
    Exoskeletons,
    Jaxfruit
}

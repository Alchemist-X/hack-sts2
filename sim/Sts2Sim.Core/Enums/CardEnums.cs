namespace Sts2Sim.Core;

public enum CardType
{
    None,
    Attack,
    Skill,
    Power,
    Status,
    Curse,
    Quest
}

public enum TargetType
{
    None,
    Self,
    AnyEnemy,
    AllEnemies,
    RandomEnemy,
    AnyPlayer,
    AnyAlly,
    AllAllies,
    TargetedNoCreature,
    Osty
}

public enum PileType
{
    None,
    Draw,
    Hand,
    Discard,
    Exhaust,
    Play,
    Deck
}

public enum CardKeyword
{
    None,
    Exhaust,
    Ethereal,
    Innate,
    Unplayable,
    Retain,
    Sly,
    Eternal
}

public enum CardRarity
{
    None,
    Basic,
    Common,
    Uncommon,
    Rare,
    Ancient,
    Event,
    Token,
    Status,
    Curse,
    Quest
}

public enum CardTag
{
    None,
    Strike,
    Defend,
    Minion,
    OstyAttack,
    Shiv,
    // v0.113.0 Entities.Cards/CardTag.cs:11-14 (Fool cards).
    Wah,
    Cho,
    Ki,
    Shoot
}

[Flags]
public enum UnplayableReason
{
    None = 0,
    HasUnplayableKeyword = 2,
    BlockedByHook = 4,
    BlockedByCardLogic = 8,
    EnergyCostTooHigh = 0x10,
    StarCostTooHigh = 0x20,
    NoLivingAllies = 0x40
}

public enum CardPilePosition
{
    None,
    Bottom,
    Top,
    Random
}

public enum AutoPlayType
{
    None,
    Default,
    SlyDiscard
}

public enum OrbEvokeType
{
    None,
    Front,
    All
}

public enum CardMultiplayerConstraint
{
    None,
    MultiplayerOnly,
    SingleplayerOnly
}

[Flags]
public enum KeywordSources
{
    None = 0,
    Local = 2,
    Global = 4,
    All = -1
}

public readonly record struct ResourceInfo(int EnergySpent, int EnergyValue, int StarsSpent, int StarValue);

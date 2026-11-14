namespace Sts2Sim.Core.State;

public static class StateCanonicalTags
{
    public const ushort CombatState = 0x5301;
    public const ushort Player = 0x5302;
    public const ushort Monster = 0x5303;
    public const ushort CardPile = 0x5304;
    public const ushort Creature = 0x5305;
    public const ushort MonsterList = 0x5306;
    public const ushort PlayerPersistent = 0x5307;
    public const ushort PlayerCombatExtras = 0x5308;
    public const ushort RelicList = 0x5309;
    public const ushort PotionSlots = 0x530A;
    public const ushort Deck = 0x530B;
    public const ushort MonsterKernel = 0x530C;
    public const ushort AllyList = 0x530D;
    public const ushort CombatKernel = 0x530E;
    public const ushort CombatEncounter = 0x530F;
    // Appended (v0.113.0 Fool arrows): written only for a player with at least one arrow slot.
    public const ushort PlayerArrows = 0x5310;
}

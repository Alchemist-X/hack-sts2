using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Run;

/// <summary>
/// v0.113.0 Models.Characters/Fool.cs. Unlocked by FOOL1_EPOCH (Unlocks/UnlockState.cs:52-55); the character itself is
/// registered unconditionally (ModelDb.AllCharacters, Models/ModelDb.cs:130-138, lists it last). Gender, colours, SFX,
/// animation states and the shoot-bow helpers are UI only.
/// </summary>
[VersionExclusive("0.113.0")]
public sealed class Fool : CharacterDef
{
    public const string CharacterId = "FOOL";

    // Fool.cs:40
    public const int StartingHpValue = 77;

    // Fool.cs:44
    public const int StartingGoldValue = 99;

    // Fool.cs:42 (CharacterModel.cs:67 default 0; Entities.Players/PlayerCombatState.cs:150-153 builds the slots each combat)
    public const int BaseArrowSlotCountValue = 1;

    // Fool.cs:90-106 GetArchitectAttackVfx: five entries
    public const int ArchitectAttackVfxEntries = 5;

    // Fool.cs:52-64: 5 STRIKE_FOOL, 4 DEFEND_FOOL, 1 FOOLISH_SHOT, in this order
    private static readonly IReadOnlyList<string> Deck = Array.AsReadOnly(new[]
    {
        "STRIKE_FOOL",
        "STRIKE_FOOL",
        "STRIKE_FOOL",
        "STRIKE_FOOL",
        "STRIKE_FOOL",
        "DEFEND_FOOL",
        "DEFEND_FOOL",
        "DEFEND_FOOL",
        "DEFEND_FOOL",
        "FOOLISH_SHOT"
    });

    // Fool.cs:66
    private static readonly IReadOnlyList<string> Relics = Array.AsReadOnly(new[] { "SONG_BOW" });

    public override string Id => CharacterId;

    // Fool.cs:36: UnlocksAfterRunAs => Defect
    public override string? UnlocksAfterRunAs => "DEFECT";

    public override int StartingHp => StartingHpValue;

    public override int StartingGold => StartingGoldValue;

    // MaxEnergy (CharacterModel.cs:61, 3), BaseOrbSlotCount (:65, 0) and StartingPotions (:81, empty) are not overridden.

    public override int BaseArrowSlotCount => BaseArrowSlotCountValue;

    // Fool.cs:46-50
    public override string CardPoolId => CardPools.FoolCharacterId;

    public override string RelicPoolId => RelicPools.FoolRelicPool;

    public override string PotionPoolId => PotionPools.FoolPotionPool;

    public override IReadOnlyList<string> StartingDeck => Deck;

    public override IReadOnlyList<string> StartingRelics => Relics;

    public override int ArchitectAttackVfxCount => ArchitectAttackVfxEntries;
}

namespace Sts2Sim.Core.Cards;

public static class CardCanonicalTags
{
    public const ushort CardInstance = 0xCA01;
    public const ushort EnergyCost = 0xCA02;
    public const ushort LocalCostModifier = 0xCA03;
    public const ushort VarSet = 0xCA04;
    public const ushort Var = 0xCA05;
    public const ushort TemporaryCardCost = 0xCA06;
    public const ushort CardKernel = 0xCA07;
    public const ushort CardListener = 0xCA08;
    public const ushort SovereignBladeState = 0xCA10;

    /// <summary>THE_SHOT's extra state (CardsExhaustedByFlorescence; fool/c1).</summary>
    public const ushort TheShotState = 0xCA40;

    /// <summary>SHOW_OFF's extra state (CurrentAim / IncreasedAim; fool/c3, moved from 0xCF03 into the cards range by fool/int).</summary>
    public const ushort ShowOffState = 0xCA41;

    /// <summary>
    /// Every per-card extra-state tag (<see cref="CardExtraState.WriteCanonical"/>) with its owner. A new card with an extra state
    /// takes a tag that is in no row here and adds its row (CardKernelTests checks that every *StateTag constant of a card def
    /// is listed and that the tags are unique). The extra state is hashed after the card's id, so the three pre-Fool shared
    /// tags (<see cref="LegacySharedExtraStateTags"/>) cannot be confused; they stay as they are because changing them would
    /// move the pinned hash of every state holding those cards.
    /// </summary>
    public static readonly IReadOnlyList<(ushort Tag, string Owner)> ExtraStateTags = new (ushort, string)[]
    {
        (SovereignBladeState, "SOVEREIGN_BLADE"),
        (Claw.ClawStateTag, "CLAW"),
        (Rampage.StateTag, "RAMPAGE"),
        (KinglyPunch.ExtraStateTag, "KINGLY_PUNCH"),
        (Regret.StateTag, "REGRET"),
        (Thrash.StateTag, "THRASH"),
        (Maul.ExtraStateTag, "MAUL"),
        (UpMySleeve.StateTag, "UP_MY_SLEEVE"),
        (TheShot.ExtraStateTag, "THE_SHOT"),
        (ShowOff.ExtraStateTag, "SHOW_OFF"),
        (GeneticAlgorithm.StateTag, "GENETIC_ALGORITHM"),
        (TheScythe.StateTag, "THE_SCYTHE"),
        (Guilty.StateTag, "GUILTY"),
        (Dowsing.StateTag, "DOWSING"),
        (DowsingV0111.StateTag, "DOWSING (v0.111.0 frozen copy)"),
        (SpoilsMap.StateTag, "SPOILS_MAP"),
        (MadScience.StateTag, "MAD_SCIENCE"),
    };

    /// <summary>The tags two owners share since before the Fool port (grandfathered; no new sharing is allowed).</summary>
    public static readonly IReadOnlyList<ushort> LegacySharedExtraStateTags = new ushort[]
    {
        0xCA31, // CLAW, RAMPAGE
        0xCA32, // KINGLY_PUNCH, REGRET
        0xCA33, // THRASH, MAUL
        0xCB63, // DOWSING and its v0.111.0 frozen copy (the same card)
    };
}

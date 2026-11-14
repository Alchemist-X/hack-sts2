using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ShowOff.cs (206 lines),
// read through decompiled-d009478a Models.Cards/ShowOff.cs (GAPS.md section 10).
// - Cost 1, Skill, Rare, Self (:165); keyword Exhaust (:126).
// - Vars (:157-162), in this order: IntVar("BaseAim", 5), PowerVar<AimPower>(CurrentAim) (key "AimPower"; CurrentAim starts at 5,
//   :120), PowerVar<ShowOffPower>(2) (key "ShowOffPower").
// - [SavedProperty] CurrentAim (:128-141; its setter also writes the "AimPower" var) and IncreasedAim (:143-155). They live in
//   this card's CardExtraState (ShowOffState) under the same names, which is where SavedPropertyRegistry looks.
// - OnPlay (:66, :82, state machine): AIM_POWER "AimPower" (applier owner, source this card), then SHOW_OFF_POWER "ShowOffPower";
//   if that returns a power, its ShowOffInstance = this card (the sim stores the card's instance id and deck-version id).
// - OnUpgrade (:183-188): ShowOffPower +1, UpdateAim, AimPower +0 (marks the var upgraded only).
// - IncreaseAim(n) (:190-195): IncreasedAim += n; the deck version (DeckVersion, the permanent deck card) gets IncreaseAim(n) too;
//   UpdateAim. AfterDowngraded (:197-200): UpdateAim. UpdateAim (:202-205): CurrentAim = BaseAim.IntValue + IncreasedAim.
// So Aim gained from SHOW_OFF_POWER kills is permanent for the rest of the run on the deck card.
[VersionExclusive("0.113.0")]
public sealed class ShowOff : CardDef
{
    public const string CardId = "SHOW_OFF";
    public const int Cost = 1;
    public const string BaseAimKey = "BaseAim";
    public const string AimKey = nameof(AimPower);
    public const string ShowOffPowerKey = nameof(ShowOffPower);
    public const int BaseAim = 5;
    public const decimal BaseShowOffPower = 2m;
    public const decimal ShowOffPowerUpgrade = 1m;
    public const ushort ExtraStateTag = CardCanonicalTags.ShowOffState;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public ShowOff()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new IntVar(BaseAimKey, BaseAim),
        new PowerVar<AimPower>(BaseAim),
        new PowerVar<ShowOffPower>(BaseShowOffPower)
    };

    public override CardExtraState? CreateExtraState() => new ShowOffState();

    public static int GetCurrentAim(CardInstance card) => StateOf(card).CurrentAim;

    public static int GetIncreasedAim(CardInstance card) => StateOf(card).IncreasedAim;

    /// <summary>The game's CurrentAim setter (:133-140): stores the value and writes it to the "AimPower" var. For save import.</summary>
    public static void SetCurrentAim(CardInstance card, int value)
    {
        StateOf(card).CurrentAim = value;
        card.Vars[AimKey].BaseValue = value;
    }

    /// <summary>The game's IncreasedAim setter (:148-154). For save import.</summary>
    public static void SetIncreasedAim(CardInstance card, int value) => StateOf(card).IncreasedAim = value;

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<AimPower>(cs, owner, card.Vars[AimKey].BaseValue, owner, card);
        var showOffPower = PowerCmd.Apply<ShowOffPower>(cs, owner, card.Vars[ShowOffPowerKey].BaseValue, owner, card);
        showOffPower?.SetShowOffInstance(card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[ShowOffPowerKey].UpgradeValueBy(ShowOffPowerUpgrade);
        UpdateAim(card);
        card.Vars[AimKey].UpgradeValueBy(0m);
    }

    public override void AfterDowngraded(CardInstance card)
    {
        UpdateAim(card);
    }

    // :190-195
    public static void IncreaseAim(CardInstance card, int amount)
    {
        var state = StateOf(card);
        state.IncreasedAim += amount;
        var deckVersion = card.FindDeckVersion();
        if (deckVersion != null && deckVersion.Def is ShowOff)
        {
            IncreaseAim(deckVersion, amount);
        }
        UpdateAim(card);
    }

    // :202-205
    private static void UpdateAim(CardInstance card)
    {
        SetCurrentAim(card, card.Vars[BaseAimKey].IntValue + StateOf(card).IncreasedAim);
    }

    private static ShowOffState StateOf(CardInstance card)
    {
        ArgumentNullException.ThrowIfNull(card);
        return card.Extra as ShowOffState ?? throw new ArgumentException($"{card} is not a {CardId}.", nameof(card));
    }

    private sealed class ShowOffState : CardExtraState
    {
        public int CurrentAim { get; set; } = BaseAim;

        public int IncreasedAim { get; set; }

        public override CardExtraState DeepClone() => (ShowOffState)MemberwiseClone();

        public override void WriteCanonical(CanonicalWriter w)
        {
            w.WriteTag(ExtraStateTag);
            w.WriteInt32(CurrentAim);
            w.WriteInt32(IncreasedAim);
        }
    }
}

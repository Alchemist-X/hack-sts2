namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/HarmonicShield.cs:
// cost 1, Skill, Uncommon, Self (:128), no tag, GainsBlock. Vars (:120-125): CalculationBaseVar(0), CalculationExtraVar(5),
// CalculatedBlockVar(Move) with multiplier MelodyCmd.MelodiesThisTurn(card.Owner) (:124), so block = 0 + 5 x melodies played
// this turn (0 with no melody). OnPlay (:82): cast animation (not ported), then GainBlock(owner, CalculatedBlock.Calculate(owner),
// CalculatedBlock.Props, cardPlay). This card has no tag, so it never counts itself. Upgrade (:146-149): CalculationExtra +2.
[VersionExclusive("0.113.0")]
public sealed class HarmonicShield : CardDef
{
    public const string CardId = "HARMONIC_SHIELD";
    public const int Cost = 1;
    public const decimal CalculationBase = 0m;
    public const decimal CalculationExtra = 5m;
    public const decimal CalculationExtraUpgrade = 2m;

    // HarmonicShield.cs:124 `MelodyCmd.MelodiesThisTurn(card.Owner)`
    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> MelodiesThisTurn =
        static (cs, card, _) => MelodyCmd.MelodiesThisTurn(cs, card.Owner);

    public HarmonicShield()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CalculationBaseVar(CalculationBase),
        new CalculationExtraVar(CalculationExtra),
        new CalculatedBlockVar(ValueProp.Move).WithMultiplier(MelodiesThisTurn)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var harmonicShield = play.Card;
        var owner = harmonicShield.Owner;
        var calculatedBlock = harmonicShield.Vars.CalculatedBlock;
        CreatureCmd.GainBlock(cs, owner, calculatedBlock.Calculate(cs, harmonicShield, owner), calculatedBlock.Props, play); // HarmonicShield.cs:82
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.CalculationExtra.UpgradeValueBy(CalculationExtraUpgrade); // HarmonicShield.cs:148
    }
}

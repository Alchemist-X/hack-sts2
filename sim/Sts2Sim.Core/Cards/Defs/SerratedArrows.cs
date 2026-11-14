namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/SerratedArrows.cs, read
// through decompiled-d009478a Models.Cards/SerratedArrows.cs. Cost 1, Power, Uncommon, Self (:115). Vars (:110): PowerVar<SerratedArrowsPower>(25) (key "SerratedArrowsPower").
// OnPlay (:81): SerratedArrowsPower Amount = the var's base value, applier = the owner, card source = this card. Upgrade (:135): var +25.
// TriggerAnim, Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class SerratedArrows : CardDef
{
    public const string CardId = "SERRATED_ARROWS";
    public const int Cost = 1;
    public const decimal BaseAmount = 25m;
    public const decimal AmountUpgrade = 25m;
    public const string VarKey = nameof(SerratedArrowsPower);

    public SerratedArrows()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<SerratedArrowsPower>(BaseAmount)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<SerratedArrowsPower>(cs, owner, card.Vars[VarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[VarKey].UpgradeValueBy(AmountUpgrade);
    }
}

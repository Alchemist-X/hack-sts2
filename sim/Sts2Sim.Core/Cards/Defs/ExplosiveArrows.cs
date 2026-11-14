namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ExplosiveArrows.cs, read
// through decompiled-d009478a Models.Cards/ExplosiveArrows.cs. Cost 1, Power, Rare, Self (:89). Vars (:86): PowerVar<ExplosiveArrowsPower>(6) (key "ExplosiveArrowsPower").
// OnPlay (:50): ExplosiveArrowsPower Amount = the var's base value, applier = the owner, card source = this card. Upgrade (:109): var +2.
// TriggerAnim, Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class ExplosiveArrows : CardDef
{
    public const string CardId = "EXPLOSIVE_ARROWS";
    public const int Cost = 1;
    public const decimal BaseAmount = 6m;
    public const decimal AmountUpgrade = 2m;
    public const string VarKey = nameof(ExplosiveArrowsPower);

    public ExplosiveArrows()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<ExplosiveArrowsPower>(BaseAmount)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<ExplosiveArrowsPower>(cs, owner, card.Vars[VarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[VarKey].UpgradeValueBy(AmountUpgrade);
    }
}

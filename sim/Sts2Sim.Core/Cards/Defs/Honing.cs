namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Honing.cs, read
// through decompiled-d009478a Models.Cards/Honing.cs. Cost 3, Power, Rare, Self (:115). Vars (:112): PowerVar<HoningPower>(50)
// (key "HoningPower"). OnPlay (:81): HONING_POWER Amount = the var's base value, applier = owner, card source = this card.
// Upgrade (:133-135): cost -1 (the var does not change). TriggerAnim and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Honing : CardDef
{
    public const string CardId = "HONING";
    public const int Cost = 3;
    public const int CostUpgrade = -1;
    public const decimal BaseAmount = 50m;
    public const string VarKey = nameof(HoningPower);

    public Honing()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<HoningPower>(BaseAmount)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<HoningPower>(cs, owner, card.Vars[VarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
    }
}

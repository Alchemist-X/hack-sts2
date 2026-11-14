namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Brace.cs, read
// through decompiled-d009478a Models.Cards/Brace.cs. Cost X (`HasEnergyCostX`, :123; canonical cost 0, :130), Skill, Uncommon,
// Self. Vars (:127): PowerVar<AimPower>(8) (key "AimPower"). OnPlay (:85-95): xValue = ResolveEnergyXValue(); then X separate
// AIM_POWER applications of the var's base value (applier = owner, card source = this card), so X = 0 applies nothing. Upgrade
// (:148-150): var +3. TriggerAnim and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Brace : CardDef
{
    public const string CardId = "BRACE";
    public const int Cost = 0;
    public const decimal BaseAim = 8m;
    public const decimal AimUpgrade = 3m;
    public const string AimKey = nameof(AimPower);

    public Brace()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self, costsX: true)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AimPower>(BaseAim)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        int xValue = card.ResolveEnergyXValue(cs);
        for (int i = 0; i < xValue; i++)
        {
            PowerCmd.Apply<AimPower>(cs, owner, card.Vars[AimKey].BaseValue, owner, card);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[AimKey].UpgradeValueBy(AimUpgrade);
    }
}

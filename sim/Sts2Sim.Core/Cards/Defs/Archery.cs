namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Archery.cs, read
// through decompiled-d009478a Models.Cards/Archery.cs. Cost 1, Power, Uncommon, Self (:115). Vars (:112): PowerVar<AimPower>(4) (key "AimPower").
// OnPlay (:81): ARCHERY_POWER (not AIM_POWER) Amount = the var's base value, applier = the owner, card source = this card. Upgrade (:135): var +1.
// TriggerAnim, Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Archery : CardDef
{
    public const string CardId = "ARCHERY";
    public const int Cost = 1;
    public const decimal BaseAmount = 4m;
    public const decimal AmountUpgrade = 1m;
    public const string VarKey = nameof(AimPower);

    public Archery()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AimPower>(BaseAmount)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<ArcheryPower>(cs, owner, card.Vars[VarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[VarKey].UpgradeValueBy(AmountUpgrade);
    }
}

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Nock.cs, read
// through decompiled-d009478a Models.Cards/Nock.cs. Cost 0, Skill, Common, Self (:117). Vars (:112): PowerVar<AimPower>(5) (key "AimPower").
// OnPlay (:83): AimPower Amount = the var's base value, applier = the owner, card source = this card. Upgrade (:137): var +2.
// TriggerAnim, Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Nock : CardDef
{
    public const string CardId = "NOCK";
    public const int Cost = 0;
    public const decimal BaseAmount = 5m;
    public const decimal AmountUpgrade = 2m;
    public const string VarKey = nameof(AimPower);

    public Nock()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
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
        PowerCmd.Apply<AimPower>(cs, owner, card.Vars[VarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[VarKey].UpgradeValueBy(AmountUpgrade);
    }
}

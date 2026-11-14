namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Yah.cs, read
// through decompiled-d009478a Models.Cards/Yah.cs. Cost 1, Power, Rare, Self (:115). Vars (:112): EnergyVar(1) (key "Energy").
// OnPlay (:81): YAH_POWER Amount = Energy base value, applier = owner, card source = this card. Upgrade (:133-135): Energy +1.
// TriggerAnim and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Yah : CardDef
{
    public const string CardId = "YAH";
    public const int Cost = 1;
    public const int BaseEnergy = 1;
    public const decimal EnergyUpgrade = 1m;

    public Yah()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        PowerCmd.Apply<YahPower>(cs, owner, card.Vars.Energy.BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Energy.UpgradeValueBy(EnergyUpgrade);
    }
}

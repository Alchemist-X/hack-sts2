using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C6). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Tune.cs
// (read through decompiled-d009478a Models.Cards/Tune.cs for the async body). Cost 2 Power Uncommon Self (:119); its only
// var is an EnergyVar(1) (:116, key "Energy"), and OnPlay applies TUNE_POWER with DynamicVars.Energy.BaseValue as the
// amount (:81). Upgrade: cost -1 (:139). No tags. The power-up animation and the hover tips are not ported.
[VersionExclusive("0.113.0")]
public sealed class Tune : CardDef
{
    public const string CardId = "TUNE";
    public const int Cost = 2;
    public const int BaseEnergy = 1;

    public Tune()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // Tune.cs:116
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy)
    };

    // Tune.cs:81: PowerCmd.Apply<TunePower>(owner, DynamicVars.Energy.BaseValue, owner, this)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        PowerCmd.Apply<TunePower>(cs, owner, card.Vars.Energy.BaseValue, owner, card);
    }

    // Tune.cs:137-140
    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(-1);
    }
}

using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C6). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Motif.cs
// (read through decompiled-d009478a Models.Cards/Motif.cs for the async body). Cost 2 Power Uncommon Self (:120), PowerVar<MotifPower>(1) (:117), OnPlay applies MOTIF_POWER (:81), upgrade: cost -1 (:140).
// No tags (the game class has no Tags / CanonicalTags override). The power-up animation and the hover tips are not ported.
[VersionExclusive("0.113.0")]
public sealed class Motif : CardDef
{
    public const string CardId = "MOTIF";
    public const int Cost = 2;
    public const string PowerVarKey = "MotifPower";
    public const decimal BasePower = 1m;

    public Motif()
        : base(CardId, Cost, CardType.Power, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // CanonicalVars: new PowerVar<MotifPower>(1m) (key "MotifPower")
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<MotifPower>(BasePower)
    };

    // OnPlay: PowerCmd.Apply<MotifPower>(owner, DynamicVars["MotifPower"].BaseValue, applier owner, source this card)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        PowerCmd.Apply<MotifPower>(cs, owner, card.Vars[PowerVarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(-1); // Motif.cs:138-141
    }
}

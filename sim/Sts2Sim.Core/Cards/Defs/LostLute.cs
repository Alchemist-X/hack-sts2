using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C6). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/LostLute.cs
// (read through decompiled-d009478a Models.Cards/LostLute.cs for the async body). Cost 3 Power Ancient Self (:120), PowerVar<LostLutePower>(1) (:117), OnPlay applies LOST_LUTE_POWER (:81), upgrade: cost -1 (:140).
// No tags (the game class has no Tags / CanonicalTags override). The power-up animation and the hover tips are not ported.
[VersionExclusive("0.113.0")]
public sealed class LostLute : CardDef
{
    public const string CardId = "LOST_LUTE";
    public const int Cost = 3;
    public const string PowerVarKey = "LostLutePower";
    public const decimal BasePower = 1m;

    public LostLute()
        : base(CardId, Cost, CardType.Power, CardRarity.Ancient, TargetType.Self)
    {
    }

    // CanonicalVars: new PowerVar<LostLutePower>(1m) (key "LostLutePower")
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<LostLutePower>(BasePower)
    };

    // OnPlay: PowerCmd.Apply<LostLutePower>(owner, DynamicVars["LostLutePower"].BaseValue, applier owner, source this card)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        PowerCmd.Apply<LostLutePower>(cs, owner, card.Vars[PowerVarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(-1); // LostLute.cs:138-141
    }
}

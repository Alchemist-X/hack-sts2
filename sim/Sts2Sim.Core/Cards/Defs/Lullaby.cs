using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C6). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Lullaby.cs
// (read through decompiled-d009478a Models.Cards/Lullaby.cs for the async body). Cost 0 Power Rare Self (:121), PowerVar<LullabyPower>(20) (:110), OnPlay applies LULLABY_POWER (:81), upgrade: Innate (:141).
// No tags (the game class has no Tags / CanonicalTags override). The power-up animation and the hover tips are not ported.
[VersionExclusive("0.113.0")]
public sealed class Lullaby : CardDef
{
    public const string CardId = "LULLABY";
    public const int Cost = 0;
    public const string PowerVarKey = "LullabyPower";
    public const decimal BasePower = 20m;

    public Lullaby()
        : base(CardId, Cost, CardType.Power, CardRarity.Rare, TargetType.Self)
    {
    }

    // CanonicalVars: new PowerVar<LullabyPower>(20m) (key "LullabyPower")
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<LullabyPower>(BasePower)
    };

    // OnPlay: PowerCmd.Apply<LullabyPower>(owner, DynamicVars["LullabyPower"].BaseValue, applier owner, source this card)
    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = card.Owner;
        PowerCmd.Apply<LullabyPower>(cs, owner, card.Vars[PowerVarKey].BaseValue, owner, card);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.AddKeyword(CardKeyword.Innate); // Lullaby.cs:139-142
    }
}

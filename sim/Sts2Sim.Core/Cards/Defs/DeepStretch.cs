namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/DeepStretch.cs:
// cost 1, Skill, Common, Self (:118-120), vars in order CardsVar 1 ("Cards"), PowerVar<StretchPower> 7 ("StretchPower")
// (:112-116), upgrade StretchPower +3 (:137-140; Cards stays 1). OnPlay: STRETCH_POWER of StretchPower on the owner, applier the
// owner, source this card (:65), then draw Cards (:81).
[VersionExclusive("0.113.0")]
public sealed class DeepStretch : CardDef
{
    public const string CardId = "DEEP_STRETCH";
    public const int Cost = 1;
    public const int BaseCards = 1;
    public const string StretchKey = "StretchPower";
    public const decimal BaseStretch = 7m;
    public const decimal StretchUpgrade = 3m;

    public DeepStretch()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
    {
    }

    // DeepStretch.cs:112-116
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards),
        new PowerVar<StretchPower>(BaseStretch)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var deepStretch = play.Card;
        var owner = deepStretch.Owner;
        PowerCmd.Apply<StretchPower>(cs, owner, deepStretch.Vars[StretchKey].BaseValue, owner, deepStretch); // DeepStretch.cs:65
        CardPileCmd.Draw(cs, deepStretch.Vars.Cards.BaseValue, owner); // DeepStretch.cs:81
    }

    // DeepStretch.cs:137-140
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[StretchKey].UpgradeValueBy(StretchUpgrade);
    }
}

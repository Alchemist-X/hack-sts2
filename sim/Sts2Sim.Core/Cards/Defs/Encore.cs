namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Encore.cs (read
// through decompiled-d009478a Models.Cards/Encore.cs; GAPS.md section 10): cost 0, Skill, Rare, Self (:170-172), vars in order
// EnergyVar 1 ("Energy"), CardsVar 2 ("Cards"), PowerVar<EncorePower> 1 ("EncorePower") (:161-166), upgrade Cards +1 (:189-192).
// OnPlay (REF order): gain Energy (:121), draw Cards (:110), then ENCORE_POWER of EncorePower.IntValue on the owner, applier the
// owner, source this card (:132). The PowerUp animation is not ported.
[VersionExclusive("0.113.0")]
public sealed class Encore : CardDef
{
    public const string CardId = "ENCORE";
    public const int Cost = 0;
    public const int BaseEnergy = 1;
    public const int BaseCards = 2;
    public const decimal CardsUpgrade = 1m;
    public const string PowerKey = "EncorePower";
    public const decimal BasePower = 1m;

    public Encore()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    // Encore.cs:161-166
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new EnergyVar(BaseEnergy),
        new CardsVar(BaseCards),
        new PowerVar<EncorePower>(BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var encore = play.Card;
        var owner = encore.Owner;
        PlayerCmd.GainEnergy(cs, encore.Vars.Energy.IntValue, owner); // Encore.cs:121
        CardPileCmd.Draw(cs, encore.Vars.Cards.BaseValue, owner); // Encore.cs:110
        PowerCmd.Apply<EncorePower>(cs, owner, encore.Vars[PowerKey].IntValue, owner, encore); // Encore.cs:132
    }

    // Encore.cs:189-192
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

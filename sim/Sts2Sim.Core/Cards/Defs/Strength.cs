using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Strength.cs:
// cost 0, Skill, Token, Self (:116-119), Exhaust (:110), var PowerVar<StrengthPower> 4 (key "StrengthPower", :114), upgrade
// +1 (:135-138). OnPlay (:81): STRENGTH_POWER of the var's BaseValue on the owner, applier the owner, source this card. The
// PowerUp animation (:65) is not ported.
[VersionExclusive("0.113.0")]
public sealed class Strength : CardDef
{
    public const string CardId = "STRENGTH";
    public const int Cost = 0;
    public const decimal BaseStrength = 4m;
    public const decimal StrengthUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Strength()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // Strength.cs:114
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<StrengthPower>(BaseStrength)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var strength = play.Card;
        // Strength.cs:81
        PowerCmd.Apply<StrengthPower>(cs, strength.Owner, strength.Vars[DynamicVarSet.StrengthName].BaseValue, strength.Owner, strength);
    }

    // Strength.cs:135-138
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[DynamicVarSet.StrengthName].UpgradeValueBy(StrengthUpgrade);
    }
}

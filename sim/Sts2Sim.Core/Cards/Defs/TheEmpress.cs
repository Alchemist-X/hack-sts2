using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheEmpress.cs:
// cost 0, Skill, Token, AnyEnemy (:155-158), Exhaust (:145), var DynamicVar "Power" 3 (:143, :147), upgrade +1 (:175-178).
// OnPlay: amount = Power.IntValue (:113); WEAK_POWER first (:114), then VULNERABLE_POWER (:102), both on the target with the
// owner as applier and this card as source. (PLAN.md 1.2 says Vulnerable then Weak; the state machine applies Weak first.)
// The Cast animation (:74) is not ported.
[VersionExclusive("0.113.0")]
public sealed class TheEmpress : CardDef
{
    public const string CardId = "THE_EMPRESS";
    public const int Cost = 0;
    public const string PowerKey = "Power";
    public const decimal BasePower = 3m;
    public const decimal PowerUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheEmpress()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // TheEmpress.cs:147
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DynamicVar(PowerKey, BasePower)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // TheEmpress.cs:73
        var theEmpress = play.Card;
        int amount = theEmpress.Vars[PowerKey].IntValue; // TheEmpress.cs:113
        PowerCmd.Apply<WeakPower>(cs, target, amount, theEmpress.Owner, theEmpress); // TheEmpress.cs:114
        PowerCmd.Apply<VulnerablePower>(cs, target, amount, theEmpress.Owner, theEmpress); // TheEmpress.cs:102
    }

    // TheEmpress.cs:175-178
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[PowerKey].UpgradeValueBy(PowerUpgrade);
    }
}

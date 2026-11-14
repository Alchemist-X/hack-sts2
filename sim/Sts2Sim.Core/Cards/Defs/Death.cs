using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Death.cs:
// cost 0, Skill, Token, AnyEnemy (:119-122), Exhaust (:113), var PowerVar<DoomPower> 75 (key "DoomPower", :117), upgrade
// +24 (:139-142). OnPlay (:67, :84): DOOM_POWER of the var's BaseValue on the target, applier the owner, source this card.
// The Cast animation (:68) is not ported.
[VersionExclusive("0.113.0")]
public sealed class Death : CardDef
{
    public const string CardId = "DEATH";
    public const int Cost = 0;
    public const decimal BaseDoom = 75m;
    public const decimal DoomUpgrade = 24m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Death()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // Death.cs:117
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<DoomPower>(BaseDoom)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // Death.cs:67
        var death = play.Card;
        PowerCmd.Apply<DoomPower>(cs, target, death.Vars.Doom.BaseValue, death.Owner, death); // Death.cs:84
    }

    // Death.cs:139-142
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Doom.UpgradeValueBy(DoomUpgrade);
    }
}

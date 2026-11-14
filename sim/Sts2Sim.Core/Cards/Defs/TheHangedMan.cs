using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool, tarot; batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheHangedMan.cs:
// cost 0, Skill, Token, Self (:117-119), Exhaust (:113), var HpLossVar 6 (key "HpLoss", :115), upgrade -3 (:137-140).
// OnPlay: self-damage HpLoss with Unblockable | Unpowered | Move, source this card and this play (:68), then EXTRA_TURN_POWER 1
// on the owner with the OWNER as applier and no card source (:84; PLAN.md 1.2 says applier null, KERNEL.md 3.6 corrects it).
[VersionExclusive("0.113.0")]
public sealed class TheHangedMan : CardDef
{
    public const string CardId = "THE_HANGED_MAN";
    public const int Cost = 0;
    public const decimal BaseHpLoss = 6m;
    public const decimal HpLossUpgrade = -3m;
    public const decimal ExtraTurns = 1m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheHangedMan()
        : base(CardId, Cost, CardType.Skill, CardRarity.Token, TargetType.Self)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    // TheHangedMan.cs:115
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new HpLossVar(BaseHpLoss)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theHangedMan = play.Card;
        var owner = theHangedMan.Owner;
        // TheHangedMan.cs:68
        CreatureCmd.Damage(cs, owner, theHangedMan.Vars.HpLoss.BaseValue, ValueProp.Unblockable | ValueProp.Unpowered | ValueProp.Move, theHangedMan, play);
        // TheHangedMan.cs:84
        PowerCmd.Apply<ExtraTurnPower>(cs, owner, ExtraTurns, owner, null);
    }

    // TheHangedMan.cs:137-140
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.HpLoss.UpgradeValueBy(HpLossUpgrade);
    }
}

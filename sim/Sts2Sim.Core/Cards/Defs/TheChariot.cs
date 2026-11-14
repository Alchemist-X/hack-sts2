using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot, created by MythicForm)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/TheChariot.cs:50,:87-92,:113.
[VersionExclusive("0.113.0")]
public sealed class TheChariot : CardDef
{
    public const string CardId = "THE_CHARIOT";
    public const int Cost = 0;
    public const decimal BaseDamage = 25m;
    public const decimal DamageUpgrade = 5m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public TheChariot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Token, TargetType.AllEnemies)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var theChariot = play.Card;
        DamageCmd.Attack(cs, theChariot.Vars.Damage.BaseValue).FromCard(theChariot, play).TargetingAllOpponents().Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

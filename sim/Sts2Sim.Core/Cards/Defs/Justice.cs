using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Token pool (tarot, created by MythicForm)). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Justice.cs:51,:88-93,:114.
[VersionExclusive("0.113.0")]
public sealed class Justice : CardDef
{
    public const string CardId = "JUSTICE";
    public const int Cost = 0;
    public const decimal BaseDamage = 30m;
    public const decimal DamageUpgrade = 5m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });

    public Justice()
        : base(CardId, Cost, CardType.Attack, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var justice = play.Card;
        DamageCmd.Attack(cs, justice.Vars.Damage.BaseValue).FromCard(justice, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

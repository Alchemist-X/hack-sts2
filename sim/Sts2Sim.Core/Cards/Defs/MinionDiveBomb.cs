using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

public sealed class MinionDiveBomb : CardDef
{
    public const string CardId = "MINION_DIVE_BOMB";
    public const int Cost = 0;
    public const decimal BaseDamage = 11m;
    public const decimal DamageUpgrade = 2m;
    /// <summary>v0.111.0 Models.Cards/MinionDiveBomb.cs:119 DamageVar 13 (v0.113.0: 11).</summary>
    public const decimal BaseDamageV0111 = 13m;
    /// <summary>v0.111.0 Models.Cards/MinionDiveBomb.cs:145 UpgradeValueBy(3) (v0.113.0: 2).</summary>
    public const decimal DamageUpgradeV0111 = 3m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Exhaust });
    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Minion });

    public MinionDiveBomb()
        : base(CardId, Cost, CardType.Attack, CardRarity.Token, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(GameVersions.CurrentIsV0113 ? BaseDamage : BaseDamageV0111, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(GameVersions.CurrentIsV0113 ? DamageUpgrade : DamageUpgradeV0111);
    }
}

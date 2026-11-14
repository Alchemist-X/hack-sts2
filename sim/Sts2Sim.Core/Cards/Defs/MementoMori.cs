using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// v0.113.0 rewrite (Models.Cards/MementoMori.cs:56-60,96-101,122): cost 3, Sly, RandomEnemy; hits the hittable enemy with the
// lowest current HP (first in order on ties, Enumerable.MinBy) for Damage 19 (+4). Nothing happens with no hittable enemy.
public sealed class MementoMori : CardDef
{
    public const string CardId = "MEMENTO_MORI";
    public const int Cost = 3;
    public const decimal BaseDamage = 19m;
    public const decimal DamageUpgrade = 4m;

    private static readonly ReadOnlyCollection<CardKeyword> Keywords = Array.AsReadOnly(new[] { CardKeyword.Sly });

    public MementoMori()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.RandomEnemy)
    {
    }

    public override IReadOnlyCollection<CardKeyword> CanonicalKeywords => Keywords;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var mementoMori = play.Card;
        var hittable = new List<MonsterState>(cs.Monsters.Count);
        cs.GetHittableEnemies(hittable);
        if (hittable.Count == 0)
        {
            return;
        }
        var target = hittable.MinBy(c => c.CurrentHp)!;
        DamageCmd.Attack(cs, mementoMori.Vars.Damage.IntValue).FromCard(mementoMori, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

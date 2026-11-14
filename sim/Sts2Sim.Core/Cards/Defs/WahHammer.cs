using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahHammer.cs:
// cost 1, Attack, Common, AnyEnemy (:138), tag Wah (:126), Damage 9 Move (:131), upgrade +3 (:176). OnPlay (:89): one hit of
// Damage on the target. Its own ModifyDamageMultiplicative (:142-157): x2 when the damage comes from this very card
// (cardSource == this) and the target has an IMPALED_POWER (any player's), else x1. In the sim the card listens through a
// CardListener (pattern of ChoLimbs.cs), so the doubling also applies to previews and wherever the card sits in a combat
// pile, as in the game. Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahHammer : CardDef
{
    public const string CardId = "WAH_HAMMER";
    public const int Cost = 1;
    public const decimal BaseDamage = 9m;
    public const decimal DamageUpgrade = 3m;
    public const decimal ImpaledMultiplier = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah });

    public WahHammer()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var wahHammer = play.Card;
        // WahHammer.cs:89
        DamageCmd.Attack(cs, wahHammer.Vars.Damage.BaseValue).FromCard(wahHammer, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }

    private sealed class Listener : CardListener
    {
        public Listener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

        // WahHammer.cs:142-157
        public override decimal ModifyDamageMultiplicative(RunState rs, CreatureState? target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource, CardPlay? cardPlay)
        {
            if (!ReferenceEquals(cardSource, Card))
            {
                return 1m;
            }
            if (target == null)
            {
                return 1m;
            }
            if (!target.HasPower<ImpaledPower>())
            {
                return 1m;
            }
            return ImpaledMultiplier;
        }
    }
}

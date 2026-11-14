using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/BlossomShot.cs has the
// OnPlay state machine (:31-115, ShootArrowAtTarget :75) but not the local ActionToPerform body (mangled; PLAN.md R1). Rules from
// night/fool/GAPS.md section 2, i.e. decompiled-d009478a Models.Cards/BlossomShot.cs:23-40 checked against the IL:
// cost 2, Attack, Uncommon, AnyEnemy (:140), tag Shoot (:124), DamageVar(11, Move | FromArrow) (:137), upgrade damage +3 (:161).
// OnPlay: if the target is dead, nothing (no shot, no AfterArrowShot). Otherwise ArrowCmd.ShootArrowAtTarget, the Func variant
// with card = this (so AfterArrowImpaled gets this card as source, R4). The action: an ordinary AttackCommand
// DamageCmd.Attack(Damage.BaseValue).FromCard(this, cardPlay).FromArrow().Targeting(target).Execute() (Aim / Strength / hit-count
// modifiers apply), then num = sum over every hit's results of (TotalDamage + OverkillDamage), then
// PowerCmd.Apply<StretchPower>(owner creature, num, applier = owner, cardSource = this) with no num > 0 guard. The Stretch lands
// after the attack and before the impale. No arrow: no attack and no Stretch.
[VersionExclusive("0.113.0")]
public sealed class BlossomShot : CardDef
{
    public const string CardId = "BLOSSOM_SHOT";
    public const int Cost = 2;
    public const decimal BaseDamage = 11m;
    public const decimal DamageUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public BlossomShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move | ValueProp.FromArrow)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        if (target.IsDead)
        {
            return;
        }
        ArrowCmd.ShootArrowAtTarget(cs, target, owner, card, () =>
        {
            var attack = DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).FromArrow().Targeting(target);
            attack.Execute();
            // `.Results.SelectMany(r => r).Sum(r => r.TotalDamage + r.OverkillDamage)` (GAPS.md 2, step 3.2)
            decimal num = 0m;
            var hits = attack.HitResults;
            for (int h = 0; h < hits.Count; h++)
            {
                var results = hits[h];
                for (int i = 0; i < results.Count; i++)
                {
                    num += results[i].TotalDamage + results[i].OverkillDamage;
                }
            }
            PowerCmd.Apply<StretchPower>(cs, owner, num, owner, card);
        });
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

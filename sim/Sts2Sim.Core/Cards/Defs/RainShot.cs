using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C1, Shoot). output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/RainShot.cs has the OnPlay
// state machine (target check :110, TryShootArrow :112, CreateContextAsync :195, ImpaleTarget :139, DisposeAsync :165) but not the
// local ActionToPerform body (mangled; PLAN.md R1). Rules from night/fool/GAPS.md section 3, i.e. decompiled-d009478a
// Models.Cards/RainShot.cs:19-64 checked against the IL: cost 1, Attack, Common, AnyEnemy (:275), tag Shoot (:265),
// DamageVar(12, Move | FromArrow) (:272), upgrade damage +3 (:296).
//
// OnPlay: dead target -> nothing. arrow = ArrowCmd.TryShootArrow(owner, source = this) (AfterArrowShot fires either way); no arrow
// -> stop (no damage, no context, no Aim / Quietus removal). Otherwise an AttackContext (placeholder Attack(0).FromCard
// .TargetingAllOpponents, props Move only, BeforeAttack now, AfterAttack on Dispose) around ArrowCmd.ImpaleTarget(target, arrow,
// action, card = this). The action: one CreatureCmd.Damage(target, Damage.BaseValue, Move | FromArrow, this, cardPlay) (not an
// AttackCommand: no hit-count modifiers, Aim adds its full Amount because it never latched on the Move-only placeholder),
// context.AddHit, PowerCmd.Remove<AimPower>, PowerCmd.Remove<QuietusPower>, then, if there is a first result, a splash of
// first.TotalDamage + first.OverkillDamage to the hittable teammates of first.Receiver except the target, props Move, dealer
// the owner, ModifyDamageHookType.Cap, and context.AddHit. Same shape as Omnislice.cs (v0.113.0 branch).
[VersionExclusive("0.113.0")]
public sealed class RainShot : CardDef
{
    public const string CardId = "RAIN_SHOT";
    public const int Cost = 1;
    public const decimal BaseDamage = 12m;
    public const decimal DamageUpgrade = 3m;

    // QUIETUS_POWER (batch C2) is removed by id: PowerCmd.Remove<QuietusPower>(creature) is `creature.GetPower<QuietusPower>()`, the
    // first instance of that model, which is the first power with this id (QUIETUS_POWER is not instanced).
    public const string QuietusPowerId = "QUIETUS_POWER";

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Shoot });

    public RainShot()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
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
        // RainShot.cs:110 (REF :22-25)
        if (target.IsDead)
        {
            return;
        }
        // :112 (REF :26-30)
        var arrow = ArrowCmd.TryShootArrow(cs, owner, card);
        if (arrow == null)
        {
            return;
        }
        // :195, :139, :165 (REF :31-42): the context is disposed (AfterAttack) after the impale, also on an exception.
        using var context = AttackContext.CreateContext(cs, play);
        ArrowCmd.ImpaleTarget(cs, target, arrow, () =>
        {
            // REF :47-48
            var results = new List<DamageResult>(CreatureCmd.Damage(cs, target, card.Vars.Damage.BaseValue, ValueProp.Move | ValueProp.FromArrow, card, play));
            context.AddHit(results);
            // REF :49-50
            PowerCmd.Remove<AimPower>(cs, owner);
            PowerCmd.Remove(cs, owner.GetPower(QuietusPowerId));
            // REF :51-61
            var first = results.Count > 0 ? results[0] : null;
            if (first == null)
            {
                return;
            }
            var teammates = cs.GetTeammatesOf(first.Receiver);
            var splashTargets = new List<CreatureState>(teammates.Count);
            for (int i = 0; i < teammates.Count; i++)
            {
                var e = teammates[i];
                if (!ReferenceEquals(e, target) && !splashTargets.Contains(e) && CombatStatus.IsHittable(cs, e))
                {
                    splashTargets.Add(e);
                }
            }
            if (splashTargets.Count != 0)
            {
                var splash = CreatureCmd.Damage(cs, splashTargets, first.TotalDamage + first.OverkillDamage, ValueProp.Move, owner, card, play, ModifyDamageHookType.Cap);
                context.AddHit(splash);
            }
        }, card);
    }

    // RainShot.cs:296
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

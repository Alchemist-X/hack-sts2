using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C5). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/RhythmStrike.cs:
// cost 0, Attack, Uncommon, AnyEnemy (:119), tag Strike (:94-100). Vars (:110-116): DamageVar(4, Move), CalculationBaseVar(1),
// CalculationExtraVar(1), CalculatedHitCountVar("CalculatedHits") with multiplier MelodyCmd.MelodiesThisTurn(card.Owner), so
// hits = 1 + melodies played this turn. OnPlay (:52-58): the hit count is computed before the attack
// ((int)CalculatedHits.Calculate(target)), then the attack. Upgrade (:138-141): Damage +1.
[VersionExclusive("0.113.0")]
public sealed class RhythmStrike : CardDef
{
    public const string CardId = "RHYTHM_STRIKE";
    public const int Cost = 0;
    public const decimal BaseDamage = 4m;
    public const decimal CalculationBase = 1m;
    public const decimal CalculationExtra = 1m;
    public const decimal DamageUpgrade = 1m;
    // RhythmStrike.cs `_calculatedHitsKey = "CalculatedHits"` (read through decompiled-d009478a RhythmStrike.cs:16)
    public const string CalculatedHitsKey = "CalculatedHits";

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Strike });

    // RhythmStrike.cs:115 `MelodyCmd.MelodiesThisTurn(card.Owner)`
    private static readonly Func<CombatState, CardInstance, CreatureState?, decimal> MelodiesThisTurn =
        static (cs, card, _) => MelodyCmd.MelodiesThisTurn(cs, card.Owner);

    public RhythmStrike()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CalculationBaseVar(CalculationBase),
        new CalculationExtraVar(CalculationExtra),
        new CalculatedHitCountVar(CalculatedHitsKey).WithMultiplier(MelodiesThisTurn)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target); // RhythmStrike.cs:52
        var card = play.Card;
        int hitCount = (int)((CalculatedVar)card.Vars[CalculatedHitsKey]).Calculate(cs, card, target); // RhythmStrike.cs:53
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).WithHitCount(hitCount).FromCard(card, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade); // RhythmStrike.cs:140
    }
}

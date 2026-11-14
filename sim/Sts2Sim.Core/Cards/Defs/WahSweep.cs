using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahSweep.cs:
// cost 1, Attack, Common, AllEnemies (:139), tag Wah (:121), Damage 8 Move (:126), upgrade +3 (:160). OnPlay (:84): one hit
// of Damage on every opponent. Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahSweep : CardDef
{
    public const string CardId = "WAH_SWEEP";
    public const int Cost = 1;
    public const decimal BaseDamage = 8m;
    public const decimal DamageUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah });

    public WahSweep()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AllEnemies)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var wahSweep = play.Card;
        // WahSweep.cs:84
        DamageCmd.Attack(cs, wahSweep.Vars.Damage.BaseValue).FromCard(wahSweep, play).TargetingAllOpponents().Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahCho.cs
// (order read through decompiled-d009478a Models.Cards/WahCho.cs OnPlay): cost 0, Attack, Uncommon, AnyEnemy (:199), tags
// Wah, Cho (:175-176), GainsBlock, vars Damage 3 Move, Block 3 Move (:183-184), upgrade Damage +2, Block +2 (:220-221).
// OnPlay: gain the block first (:114), then one hit of Damage on the target (:136). Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahCho : CardDef
{
    public const string CardId = "WAH_CHO";
    public const int Cost = 0;
    public const decimal BaseDamage = 3m;
    public const decimal BaseBlock = 3m;
    public const decimal DamageUpgrade = 2m;
    public const decimal BlockUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah, CardTag.Cho });

    public WahCho()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new BlockVar(BaseBlock, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var wahCho = play.Card;
        // WahCho.cs:114
        CreatureCmd.GainBlock(cs, wahCho.Owner, wahCho.Vars.Block, play);
        // WahCho.cs:136
        DamageCmd.Attack(cs, wahCho.Vars.Damage.BaseValue).FromCard(wahCho, play).Targeting(target).Execute();
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

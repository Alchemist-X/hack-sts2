using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WahChoKi.cs
// (order read through decompiled-d009478a Models.Cards/WahChoKi.cs OnPlay): cost 1, Attack, Rare, AnyEnemy (:252), tags Wah,
// Cho, Ki (:225-227), GainsBlock, vars Damage 9 Move, Block 9 Move, Cards 1 (:234-236), upgrade Damage +3, Block +3,
// Cards +1 (:273-275). OnPlay: gain the block (:142), one hit of Damage on the target (:186), then draw Cards (:164).
// Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class WahChoKi : CardDef
{
    public const string CardId = "WAH_CHO_KI";
    public const int Cost = 1;
    public const decimal BaseDamage = 9m;
    public const decimal BaseBlock = 9m;
    public const int BaseCards = 1;
    public const decimal DamageUpgrade = 3m;
    public const decimal BlockUpgrade = 3m;
    public const decimal CardsUpgrade = 1m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Wah, CardTag.Cho, CardTag.Ki });

    public WahChoKi()
        : base(CardId, Cost, CardType.Attack, CardRarity.Rare, TargetType.AnyEnemy)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new BlockVar(BaseBlock, ValueProp.Move),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var wahChoKi = play.Card;
        // WahChoKi.cs:142
        CreatureCmd.GainBlock(cs, wahChoKi.Owner, wahChoKi.Vars.Block, play);
        // WahChoKi.cs:186
        DamageCmd.Attack(cs, wahChoKi.Vars.Damage.BaseValue).FromCard(wahChoKi, play).Targeting(target).Execute();
        // WahChoKi.cs:164
        CardPileCmd.Draw(cs, wahChoKi.Vars.Cards.BaseValue, wahChoKi.Owner);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

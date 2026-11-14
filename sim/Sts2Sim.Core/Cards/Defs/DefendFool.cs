using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/DefendFool.cs:47,:81-96,:116.
[VersionExclusive("0.113.0")]
public sealed class DefendFool : CardDef
{
    public const string CardId = "DEFEND_FOOL";
    public const int Cost = 1;
    public const decimal BaseBlock = 5m;
    public const decimal BlockUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Defend });

    public DefendFool()
        : base(CardId, Cost, CardType.Skill, CardRarity.Basic, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var defendFool = play.Card;
        CreatureCmd.GainBlock(cs, defendFool.Owner, defendFool.Vars.Block, play);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

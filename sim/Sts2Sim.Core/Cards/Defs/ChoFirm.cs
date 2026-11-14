using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ChoFirm.cs:
// cost 1, Skill, Common, Self (:184), tag Cho (:162), GainsBlock, Block 6 Move (:181), upgrade +2 (:204). OnPlay: blockGains
// = 1, +1 when ArrowCmd.PlayerHasAnyArrows(owner) (an available, i.e. Retrieved, arrow; :129-133), read once before the
// first block; then gain the block blockGains times (:114-116). Animation and melody VFX not ported; ShouldGlowGold (:167)
// is UI only.
[VersionExclusive("0.113.0")]
public sealed class ChoFirm : CardDef
{
    public const string CardId = "CHO_FIRM";
    public const int Cost = 1;
    public const decimal BaseBlock = 6m;
    public const decimal BlockUpgrade = 2m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Cho });

    public ChoFirm()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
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
        var choFirm = play.Card;
        var owner = choFirm.Owner;
        // ChoFirm.cs:129-133
        int blockGains = 1;
        if (ArrowCmd.PlayerHasAnyArrows(owner))
        {
            blockGains++;
        }
        // ChoFirm.cs:114-116
        for (int i = 0; i < blockGains; i++)
        {
            CreatureCmd.GainBlock(cs, owner, choFirm.Vars.Block, play);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

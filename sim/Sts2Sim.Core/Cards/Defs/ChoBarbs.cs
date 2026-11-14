using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ChoBarbs.cs
// (order read through decompiled-d009478a Models.Cards/ChoBarbs.cs OnPlay): cost 1, Skill, Common, Self (:164), tag Cho
// (:148), GainsBlock, vars Block 7 Move, ChoBarbsPower 3 (:157-158), upgrade Block +2, ChoBarbsPower +1 (:185-186). OnPlay:
// gain the block (:112), then CHO_BARBS_POWER ChoBarbsPower on the owner, applier the owner, source this card (:101); the
// power (a TemporaryThornsPower, ported) mirrors its amount into THORNS until the end of the enemies' turn. PLAN.md lists
// the power first; the game gains the block first. Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class ChoBarbs : CardDef
{
    public const string CardId = "CHO_BARBS";
    public const int Cost = 1;
    public const decimal BaseBlock = 7m;
    public const decimal BaseBarbs = 3m;
    public const decimal BlockUpgrade = 2m;
    public const decimal BarbsUpgrade = 1m;
    public const string BarbsKey = nameof(ChoBarbsPower);

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Cho });

    public ChoBarbs()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move),
        new PowerVar<ChoBarbsPower>(BaseBarbs)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var choBarbs = play.Card;
        var owner = choBarbs.Owner;
        // ChoBarbs.cs:112
        CreatureCmd.GainBlock(cs, owner, choBarbs.Vars.Block, play);
        // ChoBarbs.cs:101
        PowerCmd.Apply<ChoBarbsPower>(cs, owner, choBarbs.Vars[BarbsKey].BaseValue, owner, choBarbs);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
        card.Vars[BarbsKey].UpgradeValueBy(BarbsUpgrade);
    }
}

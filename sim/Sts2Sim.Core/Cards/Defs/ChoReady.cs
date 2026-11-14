using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ChoReady.cs
// (order read through decompiled-d009478a Models.Cards/ChoReady.cs OnPlay): cost 1, Skill, Common, Self (:164), tag Cho
// (:148), GainsBlock, vars Block 8 Move, AimPower 3 (:157-158), upgrade Block +3, AimPower +2 (:185-186). OnPlay: gain the
// block (:112), then AIM_POWER AimPower on the owner, applier the owner, source this card (:101). PLAN.md lists the Aim
// first; the game gains the block first. Melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class ChoReady : CardDef
{
    public const string CardId = "CHO_READY";
    public const int Cost = 1;
    public const decimal BaseBlock = 8m;
    public const decimal BaseAim = 3m;
    public const decimal BlockUpgrade = 3m;
    public const decimal AimUpgrade = 2m;
    public const string AimKey = nameof(AimPower);

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Cho });

    public ChoReady()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move),
        new PowerVar<AimPower>(BaseAim)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var choReady = play.Card;
        var owner = choReady.Owner;
        // ChoReady.cs:112
        CreatureCmd.GainBlock(cs, owner, choReady.Vars.Block, play);
        // ChoReady.cs:101
        PowerCmd.Apply<AimPower>(cs, owner, choReady.Vars[AimKey].BaseValue, owner, choReady);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
        card.Vars[AimKey].UpgradeValueBy(AimUpgrade);
    }
}

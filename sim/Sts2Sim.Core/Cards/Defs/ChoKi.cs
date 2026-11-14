using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ChoKi.cs
// (order read through decompiled-d009478a Models.Cards/ChoKi.cs OnPlay; GAPS.md section 8, R6): cost 1, Skill, Uncommon,
// Self (:226), tags Cho, Ki (:204-205), GainsBlock, Block 8 Move (:212), upgrade +3 (:247). OnPlay: read the owner's
// STRETCH_POWER amount first (:155), gain the block (:156; Stretch's own block bonus sees the amount before doubling), then,
// only if the amount read was > 0, apply that much STRETCH_POWER again, applier the owner, source this card (:131). The
// Stretch spend of this play (StretchPower.AfterCardPlayed, AmountWhenCardStarted) follows after OnPlay. Animation and
// melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class ChoKi : CardDef
{
    public const string CardId = "CHO_KI";
    public const int Cost = 1;
    public const decimal BaseBlock = 8m;
    public const decimal BlockUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Cho, CardTag.Ki });

    public ChoKi()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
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
        var choKi = play.Card;
        var owner = choKi.Owner;
        // ChoKi.cs:155
        int stretchAmount = owner.GetPowerAmount<StretchPower>();
        // ChoKi.cs:156
        CreatureCmd.GainBlock(cs, owner, choKi.Vars.Block, play);
        // ChoKi.cs:131 (guarded by stretchAmount > 0)
        if (stretchAmount > 0)
        {
            PowerCmd.Apply<StretchPower>(cs, owner, stretchAmount, owner, choKi);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

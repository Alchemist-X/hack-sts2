using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C4). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ChoChorus.cs
// (order read through decompiled-d009478a Models.Cards/ChoChorus.cs OnPlay): cost 3, Skill, Rare, Self (:210), tag Cho
// (:200), GainsBlock, Block 12 Move (:205), upgrade +3 (:231). OnPlay: gain the block (:112); then take a snapshot of the
// owner's hand cards that carry a Wah or a Ki tag, in hand order (:135, ToList), and autoplay each one with no target
// (:156, CardCmd.AutoPlay(choiceContext, card, null)). Cards drawn by those autoplays are not in the snapshot. The
// autoplays are finished plays, so they count as melodies for later cards. Animation and melody VFX not ported.
[VersionExclusive("0.113.0")]
public sealed class ChoChorus : CardDef
{
    public const string CardId = "CHO_CHORUS";
    public const int Cost = 3;
    public const decimal BaseBlock = 12m;
    public const decimal BlockUpgrade = 3m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Cho });

    public ChoChorus()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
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
        var choChorus = play.Card;
        var owner = choChorus.Owner;
        // ChoChorus.cs:112
        CreatureCmd.GainBlock(cs, owner, choChorus.Vars.Block, play);
        // ChoChorus.cs:135
        var list = owner.Hand.Cards.Where(static c => c.HasTag(CardTag.Wah) || c.HasTag(CardTag.Ki)).ToList();
        // ChoChorus.cs:156
        foreach (var item in list)
        {
            CardCmd.AutoPlay(cs, item, null);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

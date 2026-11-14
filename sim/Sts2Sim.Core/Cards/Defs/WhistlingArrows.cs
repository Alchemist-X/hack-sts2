namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/WhistlingArrows.cs
// (199 lines), read through decompiled-d009478a Models.Cards/WhistlingArrows.cs. Cost 0, Skill, Uncommon, Self (:162),
// GainsBlock (:157), BlockVar(3, Move) (:159), +1 on upgrade (:195-197). OnPlay (:121): gain the block. Its AfterArrowShot
// (:181, body :57): when this card's owner shot an arrow (the hook's arrow is not null, so a shot attempt with no available
// arrow does not count) while this card is in the discard pile, it moves to the hand (:59, CardPileCmd.Add, which handles a
// full hand as for any other card).
[VersionExclusive("0.113.0")]
public sealed class WhistlingArrows : CardDef
{
    public const string CardId = "WHISTLING_ARROWS";
    public const int Cost = 0;
    public const decimal BaseBlock = 3m;
    public const decimal BlockUpgrade = 1m;

    public WhistlingArrows()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move)
    };

    public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        CreatureCmd.GainBlock(cs, CombatStatus.CardOwner(cs, card), card.Vars.Block, play); // :121
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }

    private sealed class Listener : CardListener
    {
        public Listener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

        // :57 `owner == base.Owner && arrow != null && base.Pile.Type == PileType.Discard`, then :59 Add(this, Hand).
        public override void AfterArrowShot(CombatState cs, PlayerState owner, ArrowSlot? arrow, CardInstance? source)
        {
            if (owner.CombatId != CombatStatus.CardOwner(cs, Card).CombatId || arrow == null)
            {
                return;
            }
            if (Card.GetCombatPile(cs)?.Type != PileType.Discard)
            {
                return;
            }
            CardPileCmd.Add(cs, Card, PileType.Hand);
        }
    }
}

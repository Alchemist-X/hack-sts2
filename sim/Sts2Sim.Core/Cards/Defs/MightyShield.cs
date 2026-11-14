namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Event pool; ShrineOfTheWarlord). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/
// MightyShield.cs: cost 1, Block 20 (+5) (:127-134, :154), then Cards (3) Dazed into the draw pile at random positions (:94).
[VersionExclusive("0.113.0")]
public sealed class MightyShield : CardDef
{
    public const string CardId = "MIGHTY_SHIELD";
    public const int Cost = 1;
    public const decimal BaseBlock = 20m;
    public const int BaseCards = 3;
    public const decimal BlockUpgrade = 5m;
    public const string DazedCardId = "DAZED";

    public MightyShield()
        : base(CardId, Cost, CardType.Skill, CardRarity.Event, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var mightyShield = play.Card;
        var owner = mightyShield.Owner;
        CreatureCmd.GainBlock(cs, owner, mightyShield.Vars.Block, play);
        for (int i = 0; i < mightyShield.Vars.Cards.IntValue; i++)
        {
            var card = cs.CreateCard(DazedCardId, owner);
            CardPileCmd.AddGeneratedCardToCombat(cs, card, PileType.Draw, owner, CardPilePosition.Random);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

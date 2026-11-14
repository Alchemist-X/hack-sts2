namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Jest.cs:
// cost 2, Skill, Common, Self (:126), GainsBlock (:117). Vars Block 14 (Move), Cards 1 in that order (:119-122); upgrade +4
// Block (:144-146). OnPlay: gain Block with this play (:65), then Cards SADNESS into the hand, owner as creator (:86).
[VersionExclusive("0.113.0")]
public sealed class Jest : CardDef
{
    public const string CardId = "JEST";
    public const int Cost = 2;
    public const decimal BaseBlock = 14m;
    public const int BaseCards = 1;
    public const decimal BlockUpgrade = 4m;

    public Jest()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    // Jest.cs:119-122
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var jest = play.Card;
        var owner = jest.Owner;
        // Jest.cs:65
        CreatureCmd.GainBlock(cs, owner, jest.Vars.Block, play);
        // Jest.cs:78-86
        var cards = new List<CardInstance>();
        for (int i = 0; i < jest.Vars.Cards.BaseValue; i++)
        {
            cards.Add(cs.CreateCard(Sadness.CardId, owner));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, cards, PileType.Hand, owner);
    }

    // Jest.cs:144-146
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

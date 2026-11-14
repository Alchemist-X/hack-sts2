namespace Sts2Sim.Core.Cards;

// v0.113.0 rewrite (Models.Cards/ExpectAFight.cs:85-103,136-137,161): flat Block 15 (+5), then every non-X Attack in hand costs
// Energy (1) less until played.
public sealed class ExpectAFight : CardDef
{
    public const string CardId = "EXPECT_A_FIGHT";
    public const int Cost = 3;
    public const decimal BaseBlock = 15m;
    public const int BaseEnergy = 1;
    public const decimal BlockUpgrade = 5m;

    public ExpectAFight()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override bool GainsBlock => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Move),
        new EnergyVar(BaseEnergy)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var expectAFight = play.Card;
        var owner = expectAFight.Owner;
        CreatureCmd.GainBlock(cs, owner, expectAFight.Vars.Block, play);
        var attacks = owner.Hand.Cards.Where(c => c.Type == CardType.Attack).ToList();
        foreach (var current in attacks)
        {
            if (!current.EnergyCost.CostsX)
            {
                current.EnergyCost.AddUntilPlayed(-expectAFight.Vars.Energy.IntValue);
            }
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Block.UpgradeValueBy(BlockUpgrade);
    }
}

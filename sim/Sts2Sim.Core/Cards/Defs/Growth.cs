namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7; Fool7Epoch). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Growth.cs: cost 1, Skill, Uncommon, Self (:159). Vars
// CalculationBase 0, CalculationExtra 4, CalculatedVar "CalculatedStretch" (multiplier: SADNESS cards in the owner's hand)
// in that order (:151-155); upgrade +2 CalculationExtra (:177-179). OnPlay: the SADNESS cards in the hand are listed and
// counted first (:73-74), each is exhausted in hand order (:90-94), then STRETCH_POWER CalculationExtra x count on the
// owner (applier owner, card source this card; :113). With no Sadness the apply is of 0 (no power).
[VersionExclusive("0.113.0")]
public sealed class Growth : CardDef
{
    public const string CardId = "GROWTH";
    public const int Cost = 1;
    public const string CalculatedStretchKey = "CalculatedStretch";
    public const decimal BaseStretchPerCard = 4m;
    public const decimal StretchUpgrade = 2m;

    // Growth.cs:155
    public static readonly Func<CombatState, CardInstance, CreatureState?, decimal> SadnessInHand = static (_, card, _) =>
    {
        var hand = card.Owner.Hand.Cards;
        int n = 0;
        for (int i = 0; i < hand.Count; i++)
        {
            if (hand[i].Id == Sadness.CardId)
            {
                n++;
            }
        }
        return n;
    };

    public Growth()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    // Growth.cs:151-155
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CalculationBaseVar(0m),
        new CalculationExtraVar(BaseStretchPerCard),
        new CalculatedVar(CalculatedStretchKey).WithMultiplier(SadnessInHand)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var growth = play.Card;
        var owner = growth.Owner;
        // Growth.cs:73-74
        var sadness = owner.Hand.Cards.Where(c => c.Id == Sadness.CardId).ToList();
        int cardCount = sadness.Count;
        // Growth.cs:90-94
        foreach (var card in sadness)
        {
            CardCmd.Exhaust(cs, card);
        }
        // Growth.cs:113
        PowerCmd.Apply<StretchPower>(cs, owner, growth.Vars.CalculationExtra.BaseValue * cardCount, owner, growth);
    }

    // Growth.cs:177-179
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.CalculationExtra.UpgradeValueBy(StretchUpgrade);
    }
}

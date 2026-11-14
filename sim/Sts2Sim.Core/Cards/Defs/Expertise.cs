namespace Sts2Sim.Core.Cards;

// v0.113.0 (Models.Cards/Expertise.cs:71-81): draw Cards, then apply RetainHandPower 1 (was: single-turn Retain on the drawn cards).
public sealed class Expertise : CardDef
{
    public const string CardId = "EXPERTISE";
    public const int Cost = 1;
    public const int BaseCards = 2;
    public const decimal CardsUpgrade = 1m;
    public const decimal RetainHandAmount = 1m;
    public const string RetainHandPowerId = "RETAIN_HAND_POWER";

    public Expertise()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var expertise = play.Card;
        if (!cs.IsV0113)
        {
            // v0.111.0 Models.Cards/Expertise.cs (OnPlay): single-turn Retain on each drawn card, no RetainHandPower
            var drawn = CardPileCmd.DrawCards(cs, expertise.Vars.Cards.IntValue, expertise.Owner);
            for (int i = 0; i < drawn.Count; i++)
            {
                CardCmd.ApplySingleTurnRetain(drawn[i]);
            }
            return;
        }
        var owner = expertise.Owner;
        CardPileCmd.DrawCards(cs, expertise.Vars.Cards.IntValue, owner);
        PowerCmd.Apply(cs, RetainHandPowerId, owner, RetainHandAmount, owner, expertise);
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

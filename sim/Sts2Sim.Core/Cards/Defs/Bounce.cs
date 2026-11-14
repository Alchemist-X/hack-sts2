namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C8). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Bounce.cs: cost 1,
// Skill, Rare, Self (:165-167), no keywords, empty CanonicalTags (:159), var PowerVar<StretchPower> 10 (key "StretchPower", :163),
// upgrade +3 (:198-201). OnPlay (:125): STRETCH_POWER of the var's BaseValue on the owner, applier the owner, source this card.
// BeforeHandDraw (card hook, :55-62): for its owner, if a finished play of THIS card happened during the owner's last player turn
// (CardPlaysFinished + HappenedLastPlayerTurn) and the card is not in the hand (no pile, or another pile), move it to the hand.
// It listens from any pile it is in (the same rule as BOLAS, Bolas.cs).
[VersionExclusive("0.113.0")]
public sealed class Bounce : CardDef
{
    public const string CardId = "BOUNCE";
    public const int Cost = 1;
    public const string StretchKey = "StretchPower";
    public const decimal BaseStretch = 10m;
    public const decimal StretchUpgrade = 3m;

    public Bounce()
        : base(CardId, Cost, CardType.Skill, CardRarity.Rare, TargetType.Self)
    {
    }

    // Bounce.cs:163
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<StretchPower>(BaseStretch)
    };

    public override AbstractModel? CreateListener(CardInstance card) => new Listener(card);

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var bounce = play.Card;
        PowerCmd.Apply<StretchPower>(cs, bounce.Owner, bounce.Vars[StretchKey].BaseValue, bounce.Owner, bounce); // Bounce.cs:125
    }

    // Bounce.cs:198-201
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars[StretchKey].UpgradeValueBy(StretchUpgrade);
    }

    // Bounce.cs:55-62
    internal static void ReturnToHandIfPlayedLastTurn(CombatState cs, CardInstance card, PlayerState player)
    {
        var owner = card.Owner;
        if (!ReferenceEquals(player, owner))
        {
            return;
        }
        if (!cs.History.AnyOf<CardPlayFinishedEntry>(e => e.Stamp.HappenedLastPlayerTurn(owner) && e.CardPlay.IsPlayOf(card)))
        {
            return;
        }
        if (card.GetPileType(cs) != PileType.Hand)
        {
            CardPileCmd.Add(cs, card, PileType.Hand);
        }
    }

    private sealed class Listener : CardListener
    {
        public Listener(CardInstance card)
            : base(card)
        {
        }

        public override AbstractModel CloneFor(CardInstance newOwner) => new Listener(newOwner);

        public override void BeforeHandDraw(CombatState cs, PlayerState player)
        {
            ReturnToHandIfPlayedLastTurn(cs, Card, player);
        }
    }
}

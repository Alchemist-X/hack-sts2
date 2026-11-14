using System.Collections.ObjectModel;

namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7; Fool7Epoch). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/SorrowfulStrike.cs: cost 1, Attack, Common, AnyEnemy (:141),
// tag Strike (:122-130). Vars Damage 13 (Move), Cards 2 in that order (:134-137); upgrade +4 Damage (:160-162). OnPlay: one
// attack on the target (:69), then Cards SADNESS into the hand, owner as creator (:85-93).
[VersionExclusive("0.113.0")]
public sealed class SorrowfulStrike : CardDef
{
    public const string CardId = "SORROWFUL_STRIKE";
    public const int Cost = 1;
    public const decimal BaseDamage = 13m;
    public const int BaseCards = 2;
    public const decimal DamageUpgrade = 4m;

    private static readonly ReadOnlyCollection<CardTag> Tags = Array.AsReadOnly(new[] { CardTag.Strike });

    public SorrowfulStrike()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override IReadOnlyCollection<CardTag> CanonicalTags => Tags;

    // SorrowfulStrike.cs:134-137
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = card.Owner;
        // SorrowfulStrike.cs:69
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute();
        // SorrowfulStrike.cs:85-93
        var cards = new List<CardInstance>();
        for (int i = 0; i < card.Vars.Cards.BaseValue; i++)
        {
            cards.Add(cs.CreateCard(Sadness.CardId, owner));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, cards, PileType.Hand, owner);
    }

    // SorrowfulStrike.cs:160-162
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

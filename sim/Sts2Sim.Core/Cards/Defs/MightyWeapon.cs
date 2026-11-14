namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Event pool; ShrineOfTheWarlord). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/
// MightyWeapon.cs: cost 1, Damage 25 (+5) to all enemies (:131-138, :159), then Cards (2) Dazed into the draw pile at random
// positions (:100).
[VersionExclusive("0.113.0")]
public sealed class MightyWeapon : CardDef
{
    public const string CardId = "MIGHTY_WEAPON";
    public const int Cost = 1;
    public const decimal BaseDamage = 25m;
    public const int BaseCards = 2;
    public const decimal DamageUpgrade = 5m;
    public const string DazedCardId = "DAZED";

    public MightyWeapon()
        : base(CardId, Cost, CardType.Attack, CardRarity.Event, TargetType.AllEnemies)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move),
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var mightyWeapon = play.Card;
        var owner = mightyWeapon.Owner;
        DamageCmd.Attack(cs, mightyWeapon.Vars.Damage.BaseValue).FromCard(mightyWeapon, play).TargetingAllOpponents().Execute();
        for (int i = 0; i < mightyWeapon.Vars.Cards.IntValue; i++)
        {
            var card = cs.CreateCard(DazedCardId, owner);
            CardPileCmd.AddGeneratedCardToCombat(cs, card, PileType.Draw, owner, CardPilePosition.Random);
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

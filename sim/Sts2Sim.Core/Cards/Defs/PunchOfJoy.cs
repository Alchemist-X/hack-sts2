namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/PunchOfJoy.cs:
// cost 2, Attack, Uncommon, AnyEnemy (:138). Var Damage 13 (Move) (:129); upgrade +4 (:157-159). OnPlay: one attack on the
// target (:72); then the SADNESS cards in the owner's hand (hand order, :92) are StableShuffled on CombatCardSelection
// (:95) and the first one is transformed into a new JOY (:96-97). Nothing when the hand holds no Sadness (no RNG draw).
[VersionExclusive("0.113.0")]
public sealed class PunchOfJoy : CardDef
{
    public const string CardId = "PUNCH_OF_JOY";
    public const int Cost = 2;
    public const decimal BaseDamage = 13m;
    public const decimal DamageUpgrade = 4m;

    public PunchOfJoy()
        : base(CardId, Cost, CardType.Attack, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    // PunchOfJoy.cs:129
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = card.Owner;
        // PunchOfJoy.cs:72
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute();
        // PunchOfJoy.cs:92-97
        var sadness = owner.Hand.Cards.Where(c => c.Id == Sadness.CardId).ToList();
        if (sadness.Count != 0)
        {
            sadness.StableShuffle(cs.Rng.CombatCardSelection, CardPileCmd.ShuffleOrder(cs));
            var replacement = cs.CreateCard(Joy.CardId, owner);
            CardCmd.Transform(cs, sadness[0], replacement);
        }
    }

    // PunchOfJoy.cs:157-159
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

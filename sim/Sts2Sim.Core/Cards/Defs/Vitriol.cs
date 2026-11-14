namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C7). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Vitriol.cs:
// cost 0, Skill, Uncommon, AnyEnemy (:151). Var WeakPower 2 (:142); upgrade +1 (:170-172). OnPlay state machine: anim
// (:73), then (IL_00a8, :113) WEAK_POWER on the target (applier owner, card source this card), then (IL_0133, :100-102) one
// new SADNESS into the hand with the owner as creator.
[VersionExclusive("0.113.0")]
public sealed class Vitriol : CardDef
{
    public const string CardId = "VITRIOL";
    public const int Cost = 0;
    public const decimal BaseWeak = 2m;
    public const decimal WeakUpgrade = 1m;

    public Vitriol()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    // Vitriol.cs:142
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<WeakPower>(BaseWeak)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = card.Owner;
        // Vitriol.cs:113
        PowerCmd.Apply<WeakPower>(cs, target, card.Vars.Weak.BaseValue, owner, card);
        // Vitriol.cs:100-102
        var sadness = cs.CreateCard(Sadness.CardId, owner);
        CardPileCmd.AddGeneratedCardToCombat(cs, sadness, PileType.Hand, owner);
    }

    // Vitriol.cs:170-172
    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Weak.UpgradeValueBy(WeakUpgrade);
    }
}

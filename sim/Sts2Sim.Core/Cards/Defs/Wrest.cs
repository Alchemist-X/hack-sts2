namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Wrest.cs (167
// lines), read through decompiled-d009478a Models.Cards/Wrest.cs. Cost 0, Skill, Uncommon, AnyEnemy (:144), CardsVar(2) (:141),
// +1 on upgrade (:163-165). OnPlay: only if the target is impaled by this player's arrow (:75): dislodge this player's arrows
// one at a time while any is left (:81-83, source this card), then draw Cards (:93). On a target with no arrow of this player
// nothing happens (no draw). ShouldGlowGoldInternal (:127-135) is UI.
[VersionExclusive("0.113.0")]
public sealed class Wrest : CardDef
{
    public const string CardId = "WREST";
    public const int Cost = 0;
    public const int BaseCards = 2;
    public const decimal CardsUpgrade = 1m;

    public Wrest()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(BaseCards)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        if (!ArrowCmd.CreatureIsImpaledByPlayersArrow(target, owner)) // :75
        {
            return;
        }
        while (ArrowCmd.CreatureIsImpaledByPlayersArrow(target, owner)) // :81
        {
            ArrowCmd.DislodgeArrow(cs, target, owner, card); // :83
        }
        CardPileCmd.Draw(cs, card.Vars.Cards.BaseValue, owner); // :93
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Cards.UpgradeValueBy(CardsUpgrade);
    }
}

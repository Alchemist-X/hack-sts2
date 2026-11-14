namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/Recall.cs (202
// lines), read through decompiled-d009478a Models.Cards/Recall.cs. Cost 1, Skill, Common, AnyEnemy (:179), no vars, upgrade
// cost -1 (:198-200). OnPlay: only if the target is impaled by this player's arrow (:78): dislodge this player's arrows from it
// one at a time while any is left (:101-103, ArrowCmd.DislodgeArrow with this card as source; the emptied power is removed),
// then the player picks one card from the discard pile (:113, no filter) and it goes on top of the draw pile (:128). On a
// target with no arrow of this player nothing happens (no selection). ShouldGlowGoldInternal (:163-172) is UI.
[VersionExclusive("0.113.0")]
public sealed class Recall : CardDef
{
    public const string CardId = "RECALL";
    public const int Cost = 1;
    public const int CostUpgrade = -1;
    public const int SelectCount = 1;

    public Recall()
        : base(CardId, Cost, CardType.Skill, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        if (!ArrowCmd.CreatureIsImpaledByPlayersArrow(target, owner)) // :78
        {
            return;
        }
        while (ArrowCmd.CreatureIsImpaledByPlayersArrow(target, owner)) // :101
        {
            ArrowCmd.DislodgeArrow(cs, target, owner, card); // :103
        }
        var prefs = new CardSelectorPrefs(SelectionScreenPromptKey, SelectCount); // :113
        var picked = CardSelectCmd.FromCombatPile(cs, owner.DiscardPile, owner, prefs, ChoiceSource.For(card, "OnPlay")).FirstOrDefault();
        if (picked != null)
        {
            CardPileCmd.Add(cs, picked, PileType.Draw, CardPilePosition.Top); // :128
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
    }
}

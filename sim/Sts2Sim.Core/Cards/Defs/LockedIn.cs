namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/LockedIn.cs (139
// lines), read through decompiled-d009478a Models.Cards/LockedIn.cs. Cost 1, Skill, Uncommon, Self (:117), no vars, upgrade cost
// -1 (:135-137). OnPlay: the player picks one Shoot card from the draw pile (:64, filter `c.Tags.Contains(CardTag.Shoot)`;
// CardSelectCmd shows draw-pile options sorted, as for every draw-pile selection) and it goes to the hand (:84).
[VersionExclusive("0.113.0")]
public sealed class LockedIn : CardDef
{
    public const string CardId = "LOCKED_IN";
    public const int Cost = 1;
    public const int CostUpgrade = -1;
    public const int SelectCount = 1;

    public LockedIn()
        : base(CardId, Cost, CardType.Skill, CardRarity.Uncommon, TargetType.Self)
    {
    }

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        var prefs = new CardSelectorPrefs(SelectionScreenPromptKey, SelectCount); // :64
        var picked = CardSelectCmd.FromCombatPile(cs, owner.DrawPile, owner, prefs, static c => c.HasTag(CardTag.Shoot), ChoiceSource.For(card, "OnPlay")).FirstOrDefault();
        if (picked != null)
        {
            CardPileCmd.Add(cs, picked, PileType.Hand); // :84
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.EnergyCost.UpgradeBy(CostUpgrade);
    }
}

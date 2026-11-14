namespace Sts2Sim.Core.Cards;

// NEW in v0.113.0 (Fool pool, Fool2Epoch, batch C2). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Cards/ArrowStab.cs
// (190 lines), read through decompiled-d009478a Models.Cards/ArrowStab.cs. Cost 1, Attack, Common, AnyEnemy (:167), no tag,
// DamageVar(9, Move) (:162; a plain attack, not FromArrow), +3 on upgrade (:186-188). OnPlay: a plain attack (:78), then, if
// the owner has an available arrow and fewer than MaxCardsInHand cards in hand (:126), the player picks one Shoot card from
// the discard pile (:128, filter `c.Tags.Contains(CardTag.Shoot)`) and it goes to the hand (:113). ShouldGlowGoldInternal
// (:164) and the hit VFX are UI.
[VersionExclusive("0.113.0")]
public sealed class ArrowStab : CardDef
{
    public const string CardId = "ARROW_STAB";
    public const int Cost = 1;
    public const decimal BaseDamage = 9m;
    public const decimal DamageUpgrade = 3m;
    public const int SelectCount = 1;

    public ArrowStab()
        : base(CardId, Cost, CardType.Attack, CardRarity.Common, TargetType.AnyEnemy)
    {
    }

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(BaseDamage, ValueProp.Move)
    };

    public override void OnPlay(CombatState cs, CardPlay play)
    {
        var target = play.Target;
        ArgumentNullException.ThrowIfNull(target);
        var card = play.Card;
        var owner = CombatStatus.CardOwner(cs, card);
        // :78
        DamageCmd.Attack(cs, card.Vars.Damage.BaseValue).FromCard(card, play).Targeting(target).Execute();
        // :126 (both conditions read after the attack)
        if (ArrowCmd.PlayerHasAnyArrows(owner) && owner.Hand.Cards.Count < CardPile.MaxCardsInHand)
        {
            // :128
            var prefs = new CardSelectorPrefs(SelectionScreenPromptKey, SelectCount);
            var picked = CardSelectCmd.FromCombatPile(cs, owner.DiscardPile, owner, prefs, static c => c.HasTag(CardTag.Shoot), ChoiceSource.For(card, "OnPlay")).FirstOrDefault();
            if (picked != null)
            {
                // :113
                CardPileCmd.Add(cs, picked, PileType.Hand);
            }
        }
    }

    public override void OnUpgrade(CardInstance card)
    {
        card.Vars.Damage.UpgradeValueBy(DamageUpgrade);
    }
}

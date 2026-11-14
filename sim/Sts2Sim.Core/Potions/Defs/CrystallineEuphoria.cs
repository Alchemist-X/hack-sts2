using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Potions;

// NEW in v0.113.0 (Fool potion, Fool4Epoch, batch C7). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Potions/CrystallineEuphoria.cs: Rare (:129), CombatOnly (:131),
// AnyPlayer (:133), var Cards 3 (:135). OnUse (:144, state machine :68-98): Cards new JOY cards owned by the target player
// into the hand (creator: the potion's owner, :76); then, after that add, as many new SADNESS cards as the target's hand has
// free slots (CardPile.MaxCardsInHand - hand count, :92), also into the hand with the potion's owner as creator (:98).
[VersionExclusive("0.113.0")]
public sealed class CrystallineEuphoria : PotionModel
{
    public const string PotionId = "CRYSTALLINE_EUPHORIA";

    public override string Id => PotionId;

    public override PotionRarity Rarity => PotionRarity.Rare;

    public override PotionUsage Usage => PotionUsage.CombatOnly;

    public override TargetType TargetType => TargetType.AnyPlayer;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new CardsVar(3)
    };

    protected override void OnUse(RunState rs, CreatureState? target)
    {
        AssertValidForTargetedPotion(target);
        var cs = RequireCombat(rs);
        var targetPlayer = (PlayerState)target!;
        // CrystallineEuphoria.cs:70-76
        var joy = new List<CardInstance>();
        for (int i = 0; i < DynamicVars.Cards.BaseValue; i++)
        {
            joy.Add(cs.CreateCard(Joy.CardId, targetPlayer));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, joy, PileType.Hand, Owner);
        // CrystallineEuphoria.cs:92-98
        int free = CardPile.MaxCardsInHand - targetPlayer.Hand.Count;
        var sadness = new List<CardInstance>();
        for (int j = 0; j < free; j++)
        {
            sadness.Add(cs.CreateCard(Sadness.CardId, targetPlayer));
        }
        CardPileCmd.AddGeneratedCardsToCombat(cs, sadness, PileType.Hand, Owner);
    }
}

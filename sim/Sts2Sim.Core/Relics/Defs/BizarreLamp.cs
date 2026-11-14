using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/BizarreLamp.cs. Fool pool, Shop rarity. JOY and SADNESS are batch-2 cards
// ([VersionExclusive("0.113.0")]), so this relic is too.
[VersionExclusive("0.113.0")]
public sealed class BizarreLamp : RelicModel
{
    public const string RelicId = "BIZARRE_LAMP";

    public const string JoyCardId = "JOY";

    public const string SadnessCardId = "SADNESS";

    public override string Id => RelicId;

    // Models.Relics/BizarreLamp.cs:96
    public override RelicRarity Rarity => RelicRarity.Shop;

    // Models.Relics/BizarreLamp.cs:105 (state machine :57-63): owner's first turn, a JOY then a SADNESS into the hand
    public override void BeforeHandDraw(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner) || Owner.TurnNumber > 1)
        {
            return;
        }
        var cards = new List<CardInstance>(2)
        {
            cs.CreateCard(JoyCardId, Owner),
            cs.CreateCard(SadnessCardId, Owner)
        };
        CardPileCmd.AddGeneratedCardsToCombat(cs, cards, PileType.Hand, Owner);
    }
}

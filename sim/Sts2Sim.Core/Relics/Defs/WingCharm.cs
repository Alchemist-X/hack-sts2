namespace Sts2Sim.Core.Relics;

public sealed class WingCharm : RelicModel
{
    public const string RelicId = "WING_CHARM";

    private const string SwiftAmountKey = "SwiftAmount";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Shop;

    protected override IEnumerable<DynamicVar> CanonicalVars => new[]
    {
        new DynamicVar(SwiftAmountKey, 1m)
    };

    public override bool TryModifyCardRewardOptionsLate(RunState rs, PlayerState player, List<CardCreationResult> cardRewardOptions, CardCreationOptions creationOptions)
    {
        if (!ReferenceEquals(player, Owner))
        {
            return false;
        }
        var canonicalSwift = new Swift();
        var val = cardRewardOptions.Where(r => canonicalSwift.CanEnchant(r.Card)).ToList();
        if (val.Count == 0)
        {
            return false;
        }
        // v0.113.0: Owner.PlayerRng.Rewards (Models.Relics/WingCharm.cs:37; was RunState.Rng.Niche)
        if (rs.IsV0113 && Owner.PlayerRng == null)
        {
            return false;
        }
        var cardCreationResult = (rs.IsV0113 ? Owner.PlayerRng!.Rewards : rs.Rng.Niche).NextItem(val); // v0.111.0 runs: Niche
        if (cardCreationResult == null)
        {
            return false;
        }
        var card = MoltenEgg.CloneRunCard(rs, cardCreationResult.Card);
        CardCmd.Enchant<Swift>(card, DynamicVars[SwiftAmountKey].BaseValue);
        cardCreationResult.ModifyCard(card, this);
        return true;
    }
}

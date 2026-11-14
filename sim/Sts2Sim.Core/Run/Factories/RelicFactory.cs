namespace Sts2Sim.Core.Run;

public static class RelicFactory
{
    public const string FallbackRelicId = "CIRCLET";

    public const float CommonThreshold = 0.5f;

    public const float UncommonThreshold = 0.83f;

    private static readonly Func<string, bool> AcceptAll = static _ => true;

    /// <summary>
    /// v0.113.0 events roll the rarity on their own <paramref name="rng"/> (RelicFactory.PullNextRelicFromFront(player, rng),
    /// RelicFactory.cs of v0.113.0); a v0.111.0 run keeps the player's Rewards roll (PullNextRelicFromFront(player)).
    /// </summary>
    public static RelicModel PullNextRelicFromFront(RunState rs, PlayerState player, Rng rng)
        => PullNextRelicFromFront(rs, player, rs.IsV0113 ? RollRarity(rng) : RollRarity(player), AcceptAll);

    public static RelicModel PullNextRelicFromFront(RunState rs, PlayerState player) => PullNextRelicFromFront(rs, player, RollRarity(player), AcceptAll);

    public static RelicModel PullNextRelicFromFront(RunState rs, PlayerState player, RelicRarity rarity) => PullNextRelicFromFront(rs, player, rarity, AcceptAll);

    public static RelicModel PullNextRelicFromFront(RunState rs, PlayerState player, RelicRarity rarity, Func<string, bool> filter)
    {
        string relicId = PullNextRelicIdFromFront(rs, player, rarity, filter);
        return RelicRegistry.Create(relicId);
    }

    public static string PullNextRelicIdFromFront(RunState rs, PlayerState player, RelicRarity rarity, Func<string, bool> filter)
    {
        ArgumentNullException.ThrowIfNull(rs);
        var bag = RequirePlayerBag(player);
        string relicId = bag.PullFromFront(rarity, filter, rs) ?? FallbackRelicId;
        rs.SharedRelicGrabBag?.Remove(relicId);
        return relicId;
    }

    public static RelicModel PullNextRelicFromBack(RunState rs, PlayerState player) => PullNextRelicFromBack(rs, player, RollRarity(player), AcceptAll);

    public static RelicModel PullNextRelicFromBack(RunState rs, PlayerState player, RelicRarity rarity, Func<string, bool> filter)
    {
        string relicId = PullNextRelicIdFromBack(rs, player, rarity, filter);
        return RelicRegistry.Create(relicId);
    }

    public static string PullNextRelicIdFromBack(RunState rs, PlayerState player, RelicRarity rarity, Func<string, bool> filter)
    {
        ArgumentNullException.ThrowIfNull(rs);
        var bag = RequirePlayerBag(player);
        string relicId = bag.PullFromBack(rarity, filter, rs) ?? FallbackRelicId;
        rs.SharedRelicGrabBag?.Remove(relicId);
        return relicId;
    }

    /// <summary>
    /// Shop relic rarity: v0.113.0 Entities.Merchant/MerchantInventory.cs:205-210 and MerchantRelicEntry.cs:190 roll from
    /// <c>PlayerRng.Shops</c>; v0.111.0 used <c>RollRarity(player)</c> (the <c>Rewards</c> stream).
    /// </summary>
    public static RelicRarity RollRarityForMerchant(RunState rs, PlayerState player)
    {
        ArgumentNullException.ThrowIfNull(rs);
        ArgumentNullException.ThrowIfNull(player);
        var rng = player.PlayerRng ?? throw new InvalidOperationException("RelicFactory.RollRarity needs the player's rng set.");
        return RollRarity(rs.IsV0113 ? rng.Shops : rng.Rewards);
    }

    /// <summary>v0.113.0 name: <c>RollRarityForReward</c> (Factories/RelicFactory.cs:44-47), still the <c>Rewards</c> stream.</summary>
    public static RelicRarity RollRarity(PlayerState player)
    {
        ArgumentNullException.ThrowIfNull(player);
        var rng = player.PlayerRng ?? throw new InvalidOperationException("RelicFactory.RollRarity needs the player's rng set.");
        return RollRarity(rng.Rewards);
    }

    public static RelicRarity RollRarity(Rng rng)
    {
        ArgumentNullException.ThrowIfNull(rng);
        float num = rng.NextFloat();
        return num < CommonThreshold ? RelicRarity.Common : (!(num < UncommonThreshold) ? RelicRarity.Rare : RelicRarity.Uncommon);
    }

    private static RelicGrabBag RequirePlayerBag(PlayerState player)
    {
        ArgumentNullException.ThrowIfNull(player);
        return player.RelicGrabBag ?? throw new InvalidOperationException("RelicFactory needs the player's relic grab bag (run state).");
    }
}

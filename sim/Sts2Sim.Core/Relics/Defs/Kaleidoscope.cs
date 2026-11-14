namespace Sts2Sim.Core.Relics;

public sealed class Kaleidoscope : RelicModel
{
    public const string RelicId = "KALEIDOSCOPE";

    public const int PoolsPerReward = 3;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Ancient;

    public override bool HasUponPickupEffect => true;

    protected override IEnumerable<DynamicVar> CanonicalVars => new[]
    {
        new CardsVar(2)
    };

    public override bool IsAllowedAtNeow(RunState rs, PlayerState player)
    {
        if (base.IsAllowedAtNeow(rs, player))
        {
            // v0.113.0 Models.Relics/Kaleidoscope.cs:120: unlocked character pools == ModelDb.AllCharacters (six with the
            // Fool, Models/ModelDb.cs:130-138), so with the Fool locked Neow never offers it on v0.113.0; v0.111.0: five.
            // Counted by character: UnlockState.CharacterCardPools is Characters.Select(c => c.CardPool) (v0.113.0
            // Unlocks/UnlockState.cs:77), so the counts agree; this form also answers for a Fool-unlocked profile (parity tool).
            return rs.Unlocks.CharactersFor(rs.IsV0113).Count == CardPools.AllCharacterIdsFor(rs.IsV0113).Count;
        }
        return false;
    }

    public override void AfterObtained(RunState rs)
    {
        if (Owner.PlayerRng == null)
        {
            return;
        }
        var val = new List<Reward>();
        var rerollOptions = CardCreationOptions.ForNonCombatWithDefaultOdds(Array.Empty<CardPool>());
        var ownPool = CardPools.ForCharacter(Owner.CharacterId);
        for (int i = 0; i < DynamicVars.Cards.IntValue; i++)
        {
            var val2 = new List<CardInstance>();
            // v0.113.0 Kaleidoscope.cs:56: UnlockState.CharacterCardPools (the Fool pool joins when FOOL1_EPOCH is revealed).
            var enumerable = rs.Unlocks.CharacterCardPoolsFor(rs.IsV0113).Where(p => !ReferenceEquals(p, ownPool)).ToList()
                .StableShuffle(NonCombatGenerationRng(rs), ComparePools).Take(PoolsPerReward);
            foreach (var current in enumerable)
            {
                var options = new CardCreationOptions(new[] { current }, CardCreationSource.Other, CardRarityOddsType.RegularEncounter)
                    .WithFlags(CardCreationFlags.NoCardPoolModifications);
                val2.Add(CardFactory.CreateForReward(rs, Owner, 1, options).First().Card);
            }
            val.Add(new CardReward(val2, CardCreationSource.Other, Owner, rerollOptions));
        }
        RewardsCmd.OfferCustom(rs, Owner, val);
    }

    private static int ComparePools(CardPool a, CardPool b) => string.CompareOrdinal(a.Id, b.Id);
}

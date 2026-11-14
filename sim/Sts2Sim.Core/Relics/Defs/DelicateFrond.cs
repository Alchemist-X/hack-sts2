namespace Sts2Sim.Core.Relics;

public sealed class DelicateFrond : RelicModel
{
    public const string RelicId = "DELICATE_FROND";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Ancient;

    public override void BeforeCombatStart(RunState rs)
    {
        while (Owner.HasOpenPotionSlot)
        {
            var potion = PotionFactory.CreateRandomPotionOutOfCombat(rs, Owner, /* v0.113.0 Models.Relics/DelicateFrond.cs:60 */ (rs.IsV0113 && Owner.PlayerRng is { } prng ? prng.NonCombatGeneration : rs.Rng.CombatPotionGeneration)).ToMutable();
            if (!PotionCmd.TryToProcure(rs, potion, Owner).Success)
            {
                break;
            }
        }
    }
}

namespace Sts2Sim.Core.Cards.Enchantments;

public sealed class Sown : EnchantmentModel
{
    public const string EnchantmentId = "SOWN";

    public override string Id => EnchantmentId;

    // v0.113.0 Sown.cs: OnPlay no longer disables; AfterCardPlayed of this card does, so every (re)play of the
    // card in one CardPlay triggers while the status is still Normal.
    public override void OnPlay(CombatState cs, CardPlay? cardPlay)
    {
        if (Status == EnchantmentStatus.Normal)
        {
            PlayerCmd.GainEnergy(cs, Amount, Card!.Owner);
        }
    }

    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!ReferenceEquals(cardPlay.Card, Card))
        {
            return;
        }
        Status = EnchantmentStatus.Disabled;
    }
}

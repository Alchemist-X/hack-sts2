namespace Sts2Sim.Core.Cards.Enchantments;

public sealed class Glam : EnchantmentModel
{
    public const string EnchantmentId = "GLAM";
    public const string TimesKey = "Times";
    public const decimal BaseTimes = 1m;

    public override string Id => EnchantmentId;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new(TimesKey, BaseTimes)
    };

    // v0.113.0 Glam.cs: the UsedThisCombat flag is gone; Status Disabled is the only gate.
    public override int EnchantPlayCount(int originalPlayCount)
    {
        if (Status == EnchantmentStatus.Disabled)
        {
            return originalPlayCount;
        }
        return originalPlayCount + DynamicVars[TimesKey].IntValue;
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

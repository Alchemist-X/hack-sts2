namespace Sts2Sim.Core.Cards.Enchantments;

public sealed class Glam : EnchantmentModel
{
    public const string EnchantmentId = "GLAM";
    public const string TimesKey = "Times";
    public const decimal BaseTimes = 1m;

    /// <summary>
    /// v0.111.0 rules only (Models.Enchantments/Glam.cs:15,21-33,36,45-48,53 of v0.111.0): the UsedThisCombat flag, set by the
    /// enchanted card's first play and serialized after the vars. v0.113.0 Glam.cs dropped it (Status Disabled is the only
    /// gate), so it is never set, read or written under v0.113.0 rules.
    /// </summary>
    private bool _usedThisCombat;

    public override string Id => EnchantmentId;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new(TimesKey, BaseTimes)
    };

    public bool UsedThisCombat
    {
        get => _usedThisCombat;
        private set => _usedThisCombat = value;
    }

    public override int EnchantPlayCount(int originalPlayCount)
    {
        if (!GameVersions.CurrentIsV0113)
        {
            // v0.111.0 Glam.cs:34-41
            if (UsedThisCombat)
            {
                return originalPlayCount;
            }
            return originalPlayCount + DynamicVars[TimesKey].IntValue;
        }
        // v0.113.0 Glam.cs: the UsedThisCombat flag is gone; Status Disabled is the only gate.
        if (Status == EnchantmentStatus.Disabled)
        {
            return originalPlayCount;
        }
        return originalPlayCount + DynamicVars[TimesKey].IntValue;
    }

    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!GameVersions.CurrentIsV0113)
        {
            // v0.111.0 Glam.cs:43-56
            if (UsedThisCombat)
            {
                return;
            }
            if (!ReferenceEquals(cardPlay.Card, Card))
            {
                return;
            }
            UsedThisCombat = true;
            Status = EnchantmentStatus.Disabled;
            return;
        }
        if (!ReferenceEquals(cardPlay.Card, Card))
        {
            return;
        }
        Status = EnchantmentStatus.Disabled;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        // v0.111.0 layout: the flag after the vars; v0.113.0 writes nothing (as the base class).
        if (!GameVersions.CurrentIsV0113)
        {
            w.WriteBool(_usedThisCombat);
        }
    }
}

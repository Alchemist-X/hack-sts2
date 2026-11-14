namespace Sts2Sim.Core.Cards.Enchantments;

public sealed class TezcatarasEmber : EnchantmentModel
{
    public const string EnchantmentId = "TEZCATARAS_EMBER";
    public const string DamageKey = "Damage";
    public const decimal BaseDamage = 3m;

    public override string Id => EnchantmentId;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        // v0.113.0 TezcatarasEmber.cs:15: a plain DynamicVar("Damage", 3); v0.111.0 TezcatarasEmber.cs:13: DamageVar(3, Move)
        // (same name and value, different var class and props, which the canonical state records).
        GameVersions.CurrentIsV0113 ? new DynamicVar(DamageKey, BaseDamage) : new DamageVar(BaseDamage, ValueProp.Move)
    };

    protected override void OnEnchant()
    {
        var card = Card!;
        card.EnergyCost.UpgradeBy(-card.EnergyCost.GetWithModifiers(CostModifiers.None));
        card.AddKeyword(CardKeyword.Eternal);
    }

    public override decimal EnchantDamageAdditive(decimal originalDamage, ValueProp props)
    {
        if (!props.IsPoweredAttack())
        {
            return 0m;
        }
        return DynamicVars[DamageKey].BaseValue; // v0.111.0 DynamicVars.Damage: the same var (DamageVar.DefaultName == DamageKey)
    }
}

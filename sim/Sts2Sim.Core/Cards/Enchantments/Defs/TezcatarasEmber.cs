namespace Sts2Sim.Core.Cards.Enchantments;

public sealed class TezcatarasEmber : EnchantmentModel
{
    public const string EnchantmentId = "TEZCATARAS_EMBER";
    public const string DamageKey = "Damage";
    public const decimal BaseDamage = 3m;

    public override string Id => EnchantmentId;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        // v0.113.0 TezcatarasEmber.cs: a plain DynamicVar("Damage", 3) instead of DamageVar.
        new DynamicVar(DamageKey, BaseDamage)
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
        return DynamicVars[DamageKey].BaseValue;
    }
}

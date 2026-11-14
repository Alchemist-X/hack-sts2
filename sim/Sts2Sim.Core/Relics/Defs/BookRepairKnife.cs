namespace Sts2Sim.Core.Relics;

public sealed class BookRepairKnife : RelicModel
{
    public const string RelicId = "BOOK_REPAIR_KNIFE";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Uncommon;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new HealVar(3m)
    };

    public override void AfterDiedToDoom(CombatState cs, IReadOnlyList<CreatureState> creatures)
    {
        // v0.113.0: Models.Relics/BookRepairKnife.cs:25 counts enemies only (was: every creature but the owner)
        int num = creatures.Count(c => c.IsEnemy && c.Powers.All(p => p.ShouldOwnerDeathTriggerFatal(cs)));
        if (num == 0)
        {
            return;
        }
        CreatureCmd.Heal(cs, Owner, DynamicVars.Heal.BaseValue * num);
    }
}

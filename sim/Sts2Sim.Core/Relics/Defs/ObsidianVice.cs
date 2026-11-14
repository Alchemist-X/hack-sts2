namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/ObsidianVice.cs:19. Event relic (MuseumOfTorture).
public sealed class ObsidianVice : RelicModel
{
    public const string RelicId = "OBSIDIAN_VICE";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new DamageVar(1m, ValueProp.Unpowered)
    };

    // Models.Relics/ObsidianVice.cs:107 (state machine :58-68): at the owner's turn end, Damage x cards in hand to one random
    // hittable enemy (Rng.CombatTargets), unpowered, dealer = owner.
    public override void BeforeSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        int count = Owner.Hand.Cards.Count;
        if (count == 0)
        {
            return;
        }
        var hittable = new List<MonsterState>(cs.Monsters.Count);
        cs.GetHittableEnemies(hittable);
        var creature = cs.Rng.CombatTargets.NextItem(hittable);
        if (creature == null)
        {
            return;
        }
        decimal amount = DynamicVars.Damage.BaseValue * count;
        CreatureCmd.Damage(cs, creature, amount, ValueProp.Unpowered, Owner, null, null);
    }
}

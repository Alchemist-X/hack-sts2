namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/TormentousCollar.cs:20. Event relic (MuseumOfTorture).
public sealed class TormentousCollar : RelicModel
{
    public const string RelicId = "TORMENTOUS_COLLAR";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<WeakPower>(2m)
    };

    // Models.Relics/TormentousCollar.cs:104 (state machine :61-65): in an elite room, before the owner's first turn,
    // Weak to every hittable enemy, applier = owner.
    public override void BeforeSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        var currentRoom = RoomStack.CurrentRoom(cs.Run);
        if (currentRoom == null || currentRoom.RoomType != RoomType.Elite)
        {
            return;
        }
        if (!CombatStatus.ContainsById(participants, Owner) || Owner.TurnNumber > 1)
        {
            return;
        }
        var hittable = new List<MonsterState>(cs.Monsters.Count);
        cs.GetHittableEnemies(hittable);
        PowerCmd.Apply<WeakPower>(cs, hittable, DynamicVars.Weak.BaseValue, Owner, null);
    }
}

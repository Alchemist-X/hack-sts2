namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/BathRobes.cs:13. Event relic (ThermaeNonupeipe).
public sealed class BathRobes : RelicModel
{
    public const string RelicId = "BATH_ROBES";

    private bool _wasUsed;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    public override bool IsUsedUp => _wasUsed;

    // [SavedProperty] WasUsed (Models.Relics/BathRobes.cs:90-105)
    public bool WasUsed
    {
        get => _wasUsed;
        set
        {
            _wasUsed = value;
            if (IsUsedUp)
            {
                Status = RelicStatus.Disabled;
            }
        }
    }

    // Models.Relics/BathRobes.cs:108-117: display only (Active on a map point right before the boss)
    public override void AfterRoomEntered(RunState rs, AbstractRoom room)
    {
        if (Owner.IsDead)
        {
            return;
        }
        var current = RunLoop.CurrentMapPoint(rs);
        bool flag = rs.Map != null && current != null && rs.Map.BossMapPoint.parents.Contains(current);
        Status = flag ? RelicStatus.Active : RelicStatus.Normal;
    }

    // Models.Relics/BathRobes.cs:120 (state machine :48-64): before the boss combat, heal to full once
    public override void BeforeCombatStart(RunState rs)
    {
        var room = RoomStack.CurrentRoom(rs);
        if (WasUsed || Owner.IsDead || room == null || room.RoomType != RoomType.Boss)
        {
            return;
        }
        CreatureCmd.Heal(rs, Owner, (decimal)(Owner.MaxHp - Owner.CurrentHp));
        WasUsed = true;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(_wasUsed);
    }
}

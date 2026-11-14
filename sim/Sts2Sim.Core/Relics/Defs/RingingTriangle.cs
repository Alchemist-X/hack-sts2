namespace Sts2Sim.Core.Relics;

public sealed class RingingTriangle : RelicModel
{
    public const string RelicId = "RINGING_TRIANGLE";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Shop;

    // v0.113.0: Models.Relics/RingingTriangle.cs:94 (state machine :54-57) applies RetainHandPower(1) on entering a combat
    // room, replacing the v0.111.0 ShouldFlush override (no flush on turn 1). RetainHandPower decrements at the owner's
    // turn end, so the effect is the same first-turn retain, now visible as a power.
    // Both hook overrides stay on one type: each is inert under the other version's rules (ShouldFlush returns the default
    // true under v0.113.0; AfterRoomEntered returns at once under v0.111.0), and listener dispatch only skips non-overriding
    // types, so neither version's behaviour changes.
    public override void AfterRoomEntered(RunState rs, AbstractRoom room)
    {
        if (!rs.IsV0113 || room is not CombatRoom)
        {
            return;
        }
        var cs = rs.Combat ?? throw new InvalidOperationException("RingingTriangle.AfterRoomEntered: combat room without combat state");
        PowerCmd.Apply<RetainHandPower>(cs, Owner, 1m, Owner, null);
    }

    // v0.111.0 Models.Relics/RingingTriangle.cs:15-22: no flush at the end of the owner's first turn (06a2c25 verbatim).
    public override bool ShouldFlush(CombatState cs, PlayerState player)
    {
        if (cs.IsV0113)
        {
            return true;
        }
        if (!ReferenceEquals(player, Owner))
        {
            return true;
        }
        return Owner.TurnNumber > 1;
    }
}

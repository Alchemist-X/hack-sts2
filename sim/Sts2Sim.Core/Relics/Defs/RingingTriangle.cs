namespace Sts2Sim.Core.Relics;

public sealed class RingingTriangle : RelicModel
{
    public const string RelicId = "RINGING_TRIANGLE";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Shop;

    // v0.113.0: Models.Relics/RingingTriangle.cs:94 (state machine :54-57) applies RetainHandPower(1) on entering a combat
    // room, replacing the v0.111.0 ShouldFlush override (no flush on turn 1). RetainHandPower decrements at the owner's
    // turn end, so the effect is the same first-turn retain, now visible as a power.
    public override void AfterRoomEntered(RunState rs, AbstractRoom room)
    {
        if (room is not CombatRoom)
        {
            return;
        }
        var cs = rs.Combat ?? throw new InvalidOperationException("RingingTriangle.AfterRoomEntered: combat room without combat state");
        PowerCmd.Apply<RetainHandPower>(cs, Owner, 1m, Owner, null);
    }
}

namespace Sts2Sim.Core.Powers;

public sealed class BufferPower : PowerModel
{
    public const string PowerId = "BUFFER_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override decimal ModifyHpLostAfterOstyLate(RunState rs, CreatureState target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource)
    {
        if (!ReferenceEquals(target, Owner))
        {
            return amount;
        }
        // v0.113.0: Models.Powers/BufferPower.cs:91-94 (Brightest Flame's HP loss is not prevented).
        // v0.111.0 (Models.Powers/BufferPower.cs:84-90 of the v0.111.0 decompile): every HP loss of the owner is prevented.
        if ((rs?.IsV0113 ?? GameVersions.CurrentIsV0113) && cardSource != null && string.Equals(cardSource.Id, BrightestFlame.CardId, StringComparison.Ordinal))
        {
            return amount;
        }
        return 0m;
    }

    public override void AfterModifyingHpLostAfterOsty(RunState rs)
    {
        PowerCmd.Decrement(rs.Combat!, this);
    }
}

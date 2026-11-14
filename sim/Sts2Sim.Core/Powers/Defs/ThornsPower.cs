namespace Sts2Sim.Core.Powers;

public sealed class ThornsPower : PowerModel
{
    public const string PowerId = "THORNS_POWER";

    // v0.111.0 only: the Omnislice exception (Models.Powers/ThornsPower.cs:61 old tree) is gone in v0.113.0.
    public const string OmnisliceCardId = "OMNISLICE";

    public const ValueProp RetaliationProps = ValueProp.Unpowered | ValueProp.SkipHurtAnim;

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void BeforeDamageReceived(RunState rs, CreatureState target, decimal amount, ValueProp props, CreatureState? dealer, CardInstance? cardSource)
    {
        // v0.113.0: Models.Powers/ThornsPower.cs:58 (powered attacks only; the Omnislice clause was removed, and the v0.113.0
        // Omnislice splash is itself powered, Models.Cards/Omnislice.cs:142). v0.111.0 (old ThornsPower.cs:61): powered attacks
        // or any damage whose card source is Omnislice.
        bool triggers = rs.IsV0113 ? props.IsPoweredAttack() : (props.IsPoweredAttack() || IsOmnislice(cardSource));
        if (ReferenceEquals(target, Owner) && dealer != null && triggers)
        {
            CreatureCmd.Damage(rs.Combat!, dealer, Amount, RetaliationProps, Owner, null, null);
        }
    }

    private static bool IsOmnislice(CardInstance? cardSource)
        => cardSource != null && string.Equals(cardSource.Id, OmnisliceCardId, StringComparison.Ordinal);
}

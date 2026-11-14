namespace Sts2Sim.Core.State;

// v0.113.0 Entities.FoolArrows/ArrowStatus.cs. Retrieved = available to shoot; Away = impaled in a creature; Destroyed = gone for
// the rest of the combat (QUIETUS). The default (0) is Retrieved, as for a new game ArrowSlot.
public enum ArrowStatus
{
    Retrieved,
    Away,
    Destroyed
}

/// <summary>
/// One Fool arrow slot. v0.113.0 Entities.FoolArrows/ArrowSlot.cs: the game slot holds its owning Player, a Status and
/// DestroyAfterImpaled. The sim adds <see cref="Index"/> (the slot's position in <see cref="PlayerState.Arrows"/>, which never
/// shrinks during a combat) so that IMPALED_POWER can name its arrows by index and survive cloning. A slot is cloned with its
/// player (<see cref="CloneFor"/>), so a slot reference is valid only inside one state; models must not keep one across actions.
/// </summary>
public sealed class ArrowSlot
{
    public ArrowSlot(PlayerState owner, int index)
    {
        ArgumentNullException.ThrowIfNull(owner);
        Owner = owner;
        Index = index;
    }

    public PlayerState Owner { get; }

    public int Index { get; }

    public ArrowStatus Status { get; set; }

    // "This is important to get Quietus to work correctly." (ArrowSlot.cs)
    public bool DestroyAfterImpaled { get; set; }

    public bool IsAvailable => Status == ArrowStatus.Retrieved;

    internal ArrowSlot CloneFor(PlayerState newOwner) => new(newOwner, Index)
    {
        Status = Status,
        DestroyAfterImpaled = DestroyAfterImpaled
    };

    public override string ToString() => $"Arrow#{Index}({Status}{(DestroyAfterImpaled ? ",destroy" : "")})";
}

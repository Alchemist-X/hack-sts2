namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool arrows). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/ImpaledPower.cs (579 lines,
// state machines) read through the reference-assembly decompile decompiled-d009478a Models.Powers/ImpaledPower.cs (133 lines; the
// line numbers below are that file's). One instance per applier (the arrow's owner) on the impaled creature. It holds that
// player's arrows in impale order and a hit counter: every 3 powered attack hits by the applier on the owner give the oldest arrow
// back (DislodgeArrow); the owner's death gives them all back. Amount stays 1 (ArrowCmd applies 1); the game shows HitCounter
// (DisplayAmount, :33). IsVisibleInternal (:35) is LocalContext.IsMe(Applier): always true in single player, so not overridden.
//
// Sim representation: the arrows are kept as slot indexes into the arrow owner's PlayerState.Arrows (which never shrinks during a
// combat), plus the owner's combat id, so a clone of the power resolves them against the cloned player. The owner id is recorded
// by AddArrow and not taken from ApplierId, because ArrowCmd.ImpaleTarget adds the arrow to an instance even when PowerCmd.Apply
// did not attach it (a target that died to the impaling attack, ArrowCmd.cs:191-206).
[VersionExclusive("0.113.0")]
public sealed class ImpaledPower : PowerModel
{
    public const string PowerId = "IMPALED_POWER";

    // :41 `new DynamicVar("HitCounter", 3m)`, :103 reset to 3.
    public const int HitCounterStart = 3;

    private List<int> _arrowIndexes = new();

    public override string Id => PowerId;

    // :27-31
    public override PowerType Type => PowerType.None;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override PowerInstanceType InstanceType => PowerInstanceType.InstancedPerApplier;

    // :45-56 (DynamicVars["HitCounter"]); also the game's DisplayAmount (:33).
    public int HitCounter { get; set; } = HitCounterStart;

    public int ArrowOwnerId { get; private set; } = NoCreature;

    public int ArrowCount => _arrowIndexes.Count;

    public IReadOnlyList<int> ArrowIndexes => _arrowIndexes;

    // :37 `Arrows`, resolved against the arrow owner in this state.
    public IReadOnlyList<ArrowSlot> GetArrows(CombatState cs)
    {
        var result = new List<ArrowSlot>(_arrowIndexes.Count);
        if (_arrowIndexes.Count == 0)
        {
            return result;
        }
        var owner = ArrowOwner(cs);
        for (int i = 0; i < _arrowIndexes.Count; i++)
        {
            result.Add(owner.Arrows[_arrowIndexes[i]]);
        }
        return result;
    }

    public bool ContainsArrow(ArrowSlot arrow) => arrow.Owner.CombatId == ArrowOwnerId && _arrowIndexes.Contains(arrow.Index);

    // :63-67
    public void AddArrow(ArrowSlot arrow)
    {
        ArgumentNullException.ThrowIfNull(arrow);
        if (ArrowOwnerId != NoCreature && ArrowOwnerId != arrow.Owner.CombatId)
        {
            throw new InvalidOperationException($"{PowerId} holds arrows of creature {ArrowOwnerId}; cannot add an arrow of {arrow.Owner.CombatId}.");
        }
        ArrowOwnerId = arrow.Owner.CombatId;
        _arrowIndexes.Add(arrow.Index);
    }

    // :69-79: first in, first out.
    public ArrowSlot RemoveFirstArrow(CombatState cs)
    {
        if (_arrowIndexes.Count == 0)
        {
            throw new InvalidOperationException("There are no arrows to remove");
        }
        var arrow = ArrowOwner(cs).Arrows[_arrowIndexes[0]];
        _arrowIndexes.RemoveAt(0);
        return arrow;
    }

    // :81-87
    public void RemoveIfNoArrows(CombatState cs)
    {
        if (_arrowIndexes.Count <= 0 && HasOwner && Owner.Powers.Contains(this))
        {
            PowerCmd.Remove(cs, this);
        }
    }

    // :95-109: only the applier's powered attack hits on the owner count.
    public override void AfterDamageReceived(RunState rs, CreatureState target, DamageResult result, ValueProp props, CreatureState? dealer, CardInstance? cardSource)
    {
        if (!ReferenceEquals(target, Owner) || dealer == null || dealer.CombatId != ApplierId || !props.IsPoweredAttack())
        {
            return;
        }
        var cs = rs.Combat ?? throw new InvalidOperationException(PowerId + ".AfterDamageReceived outside a combat");
        HitCounter--;
        if (HitCounter <= 0)
        {
            HitCounter = HitCounterStart;
            ArrowCmd.DislodgeArrow(cs, this, cardSource);
            RemoveIfNoArrows(cs);
        }
    }

    // :111-118: the owner's death gives every arrow back (with the killing card as source) while the applier lives.
    public override void AfterDeath(RunState rs, CreatureState creature, CardInstance? source, bool wasRemovalPrevented)
    {
        if (!ReferenceEquals(creature, Owner))
        {
            return;
        }
        var cs = rs.Combat ?? throw new InvalidOperationException(PowerId + ".AfterDeath outside a combat");
        var applier = GetApplier(cs);
        if (applier == null || applier.IsDead)
        {
            return;
        }
        DislodgeAllArrows(cs, source);
        PowerCmd.Remove(cs, this);
    }

    // :120-126
    public void DislodgeAllArrows(CombatState cs, CardInstance? source)
    {
        while (_arrowIndexes.Count > 0)
        {
            ArrowCmd.DislodgeArrow(cs, this, source);
        }
    }

    // :128-132
    public void ForceRemoveArrow(CombatState cs, ArrowSlot arrow)
    {
        if (arrow.Owner.CombatId == ArrowOwnerId)
        {
            _arrowIndexes.Remove(arrow.Index);
        }
        RemoveIfNoArrows(cs);
    }

    private PlayerState ArrowOwner(CombatState cs)
        => CombatStatus.FindCreature(cs, ArrowOwnerId) as PlayerState
           ?? throw new InvalidOperationException($"{PowerId}: the arrow owner {ArrowOwnerId} is not a player in this combat.");

    protected override void CopyMutableReferenceState(PowerModel source)
    {
        _arrowIndexes = new List<int>(((ImpaledPower)source)._arrowIndexes);
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(HitCounter);
        w.WriteInt32(ArrowOwnerId);
        w.WriteCount(_arrowIndexes.Count);
        for (int i = 0; i < _arrowIndexes.Count; i++)
        {
            w.WriteInt32(_arrowIndexes[i]);
        }
    }
}

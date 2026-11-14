namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/YahPower.cs (134 lines),
// read through decompiled-d009478a Models.Powers/YahPower.cs. Buff, Counter (:102). Internal data `triggeredThisTurn` (:106-110;
// a per-instance Data object, so a power re-applied as a new instance starts false; stacking keeps the instance and the flag).
// - AfterArrowDislodged (:112, state machine :60-67): an arrow of this owner (`arrow.owner.Creature == Owner`) is dislodged and the
//   flag is false -> set it, gain Amount energy (PlayerCmd.GainEnergy). Whose creature held the arrow does not matter.
// - BeforeSideTurnStart (:125-131): the owner is a participant -> the flag goes back to false.
// The flag is value state: cloned with the power and hashed. Flash is UI.
[VersionExclusive("0.113.0")]
public sealed class YahPower : PowerModel
{
    public const string PowerId = "YAH_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public bool TriggeredThisTurn { get; private set; }

    public override void AfterArrowDislodged(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
    {
        if (Owner == null || arrow.Owner.CombatId != Owner.CombatId)
        {
            return;
        }
        if (TriggeredThisTurn)
        {
            return;
        }
        TriggeredThisTurn = true;
        PlayerCmd.GainEnergy(cs, Amount, (PlayerState)Owner);
    }

    public override void BeforeSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        TriggeredThisTurn = false;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(TriggeredThisTurn);
    }
}

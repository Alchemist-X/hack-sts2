namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/ExplosiveArrowsPower.cs
// (133 lines), read through decompiled-d009478a Models.Powers/ExplosiveArrowsPower.cs. Buff, Counter (:115).
// AfterArrowImpaled (:120, state machine :62-81): if the FIRST arrow held by the impaled power belongs to this owner
// (`power.Arrows.FirstOrDefault()?.owner.Creature == Owner`; an IMPALED_POWER holds one applier's arrows only, so that is "the
// power's applier is this owner"), then CreatureCmd.Damage(every hittable enemy, Amount, Unpowered, dealer = owner). The source
// card is not read. Flash and the smoke VFX are UI.
[VersionExclusive("0.113.0")]
public sealed class ExplosiveArrowsPower : PowerModel
{
    public const string PowerId = "EXPLOSIVE_ARROWS_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public override void AfterArrowImpaled(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
    {
        if (Owner == null || power.ArrowIndexes.Count == 0 || power.ArrowOwnerId != Owner.CombatId)
        {
            return;
        }
        var hittable = new List<MonsterState>();
        cs.GetHittableEnemies(hittable);
        CreatureCmd.Damage(cs, hittable, Amount, ValueProp.Unpowered, Owner);
    }
}

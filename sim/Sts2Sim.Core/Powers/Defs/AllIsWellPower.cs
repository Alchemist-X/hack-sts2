using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C7; source ALL_IS_WELL). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/AllIsWellPower.cs: Buff (:90), Counter (:98).
// AfterCardGeneratedForCombat (:101, state machine :55-58): when a SADNESS is generated with the owner as creator, the owner
// gains Amount block, Unpowered, no card play.
[VersionExclusive("0.113.0")]
public sealed class AllIsWellPower : PowerModel
{
    public const string PowerId = "ALL_IS_WELL_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // AllIsWellPower.cs:55-58
    public override void AfterCardGeneratedForCombat(CombatState cs, CardInstance card, PlayerState? creator)
    {
        if (creator == null || !ReferenceEquals(creator, Owner) || card.Id != Sadness.CardId)
        {
            return;
        }
        CreatureCmd.GainBlock(cs, Owner, Amount, ValueProp.Unpowered, null);
    }
}

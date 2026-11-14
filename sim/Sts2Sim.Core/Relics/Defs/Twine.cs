namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0 (Fool relic pool, Rare, Fool6Epoch; batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/Twine.cs
// (113 lines), read through decompiled-d009478a Models.Relics/Twine.cs. Rare (:90). Vars (:98): BlockVar(4, Unpowered) (key
// "Block"). AfterArrowDislodged (:101, state machine :55-58): an arrow of the owner (`arrow.owner == Owner`) is dislodged ->
// CreatureCmd.GainBlock(owner, Block, no card play). Every dislodge counts (no per-turn limit); a destroyed arrow is never
// dislodged (ArrowCmd), so it gives nothing. Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Twine : RelicModel
{
    public const string RelicId = "TWINE";

    public const decimal BaseBlock = 4m;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Rare;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new BlockVar(BaseBlock, ValueProp.Unpowered)
    };

    public override void AfterArrowDislodged(CombatState cs, ImpaledPower power, ArrowSlot arrow, CardInstance? source)
    {
        if (arrow.Owner.CombatId != Owner.CombatId)
        {
            return;
        }
        CreatureCmd.GainBlock(cs, Owner, DynamicVars.Block, null);
    }
}

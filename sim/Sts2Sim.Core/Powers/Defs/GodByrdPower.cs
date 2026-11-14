using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/GodByrdPower.cs. Applied by the GOD_BYRD card (batch 2). At the start of its owner's next turn
// (AmountOnTurnStart != 0, i.e. not the turn it was applied in), Amount unpowered damage to every hittable enemy (dealer the
// owner), then the power removes itself. The BYRDINE pet's attack animation, sfx and waits (:IL_00d6-IL_01b4) are presentation.
[VersionExclusive("0.113.0")]
public sealed class GodByrdPower : PowerModel
{
    public const string PowerId = "GOD_BYRD_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    // Models.Powers/GodByrdPower.cs AfterPlayerTurnStart (state machine: [pet anim] -> Damage(HittableEnemies) -> Remove)
    public override void AfterPlayerTurnStart(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner as PlayerState) || AmountOnTurnStart == 0)
        {
            return;
        }
        var targets = cs.Monsters.Where(m => CombatStatus.IsHittable(cs, m)).Cast<CreatureState>().ToList();
        CreatureCmd.Damage(cs, targets, Amount, ValueProp.Unpowered, Owner);
        PowerCmd.Remove(cs, this);
    }
}

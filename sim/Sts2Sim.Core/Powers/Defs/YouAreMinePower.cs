using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// v0.113.0 (new): Models.Powers/YouAreMinePower.cs. Source: QUEEN_DOMINION (Models.Monsters/QueenDominion.cs, batch 4).
// Single debuff on a player: at the start of that player's turn 2 or later, Weak, Vulnerable and Frail of Amount each
// (applier null, in that order), then the power removes itself.
[VersionExclusive("0.113.0")]
public sealed class YouAreMinePower : PowerModel
{
    public const string PowerId = "YOU_ARE_MINE_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Debuff;

    public override PowerStackType StackType => PowerStackType.Single;

    // Models.Powers/YouAreMinePower.cs AfterPlayerTurnStart (state machine :80-150: Weak -> Vulnerable -> Frail -> Remove)
    public override void AfterPlayerTurnStart(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner) || player.TurnNumber < 2)
        {
            return;
        }
        PowerCmd.Apply<WeakPower>(cs, player, Amount, null, null);
        PowerCmd.Apply<VulnerablePower>(cs, player, Amount, null, null);
        PowerCmd.Apply<FrailPower>(cs, player, Amount, null, null);
        PowerCmd.Remove(cs, this);
    }
}

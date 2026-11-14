using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Powers;

// NEW in v0.113.0 (Fool, batch C6; source: LULLABY). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Powers/
// LullabyPower.cs (read through decompiled-d009478a Models.Powers/LullabyPower.cs for the async body). Buff, Counter (:94-96).
// The first time in a turn that Wah, Cho and Ki have all been played by the owner, the owner gains Amount block (Unpowered).
// ProccdThisTurn (:106-117) is value state: cloned by MemberwiseClone and hashed in WriteExtraCanonical.
[VersionExclusive("0.113.0")]
public sealed class LullabyPower : PowerModel
{
    public const string PowerId = "LULLABY_POWER";

    public override string Id => PowerId;

    public override PowerType Type => PowerType.Buff;

    public override PowerStackType StackType => PowerStackType.Counter;

    public bool ProccdThisTurn { get; private set; }

    // LullabyPower.cs:119-126: applied after all three melodies were already played this turn -> no block this turn.
    public override void AfterApplied(CombatState cs, CreatureState? applier, CardInstance? cardSource)
    {
        if (Owner is PlayerState player && AllThreeMelodies(cs, player))
        {
            ProccdThisTurn = true;
        }
    }

    // LullabyPower.cs:128-136: reset when the owner's side turn begins.
    public override void BeforeSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        ProccdThisTurn = false;
    }

    // LullabyPower.cs:56-60 (AfterCardPlayed state machine): own card, combat in progress, not yet this turn, Cho && Wah && Ki
    // played this turn -> ProccdThisTurn = true, GainBlock(Owner, Amount, Unpowered, null) (fast: VFX only).
    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!ReferenceEquals(CombatStatus.CardOwnerCreature(cs, cardPlay.Card), Owner) || !cs.IsInProgress || ProccdThisTurn)
        {
            return;
        }
        if (Owner is not PlayerState player || !AllThreeMelodies(cs, player))
        {
            return;
        }
        ProccdThisTurn = true;
        CreatureCmd.GainBlock(cs, Owner, Amount, ValueProp.Unpowered, null);
    }

    // the game's order of the checks: Cho, Wah, Ki (:56, :121); all three are pure reads.
    private static bool AllThreeMelodies(CombatState cs, PlayerState player)
        => MelodyCmd.PlayedChoThisTurn(cs, player) && MelodyCmd.PlayedWahThisTurn(cs, player) && MelodyCmd.PlayedKiThisTurn(cs, player);

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(ProccdThisTurn);
    }
}

using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0 (Fool relic pool, Rare; Fool6Epoch). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/
// ConductorsBaton.cs (read through decompiled-d009478a Models.Relics/ConductorsBaton.cs). Rarity Rare (:96).
// AfterCardPlayed (:58-62): an own card play while the combat is in progress, not yet triggered this turn, and
// MelodyCmd.MelodiesThisTurn(owner) >= 3 -> set the flag, apply CONDUCTORS_BATON_POWER 1 to the owner (applier the owner, no
// card source). BeforeSideTurnStart (:106-112): the flag is cleared when the owner's side turn begins. The game field
// _triggeredThisTurn is a plain field (no reset at combat end); it is value state here, cloned by MemberwiseClone and hashed.
[VersionExclusive("0.113.0")]
public sealed class ConductorsBaton : RelicModel
{
    public const string RelicId = "CONDUCTORS_BATON";

    public const int MelodiesNeeded = 3;

    private bool _triggeredThisTurn;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Rare;

    public bool TriggeredThisTurn => _triggeredThisTurn;

    public override void BeforeSideTurnStart(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        _triggeredThisTurn = false;
    }

    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        var card = cardPlay.Card;
        if (!card.HasOwner || !ReferenceEquals(card.Owner, Owner) || !cs.IsInProgress || _triggeredThisTurn)
        {
            return;
        }
        if (MelodyCmd.MelodiesThisTurn(cs, Owner) < MelodiesNeeded)
        {
            return;
        }
        _triggeredThisTurn = true;
        PowerCmd.Apply<ConductorsBatonPower>(cs, Owner, 1m, Owner, null);
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteBool(_triggeredThisTurn);
    }
}

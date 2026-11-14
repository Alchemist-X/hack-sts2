namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0 (Fool, batch C3; event relic pool, reached through TOUCH_OF_OROBAS from SONG_BOW). Ported from
// output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/Storyteller.cs (201 lines), read through decompiled-d009478a
// Models.Relics/Storyteller.cs. Starter (:164). Vars (:166-170), in this order: PowerVar<AimPower>(12) (key "AimPower") and
// PowerVar<AimPower>("EndOfTurnAim", 3).
// - AfterRoomEntered (:175, state machine :57-60): a CombatRoom -> AIM_POWER "AimPower" (12) on the owner.
// - BeforeSideTurnEnd (:189, state machine :127-130): the owner is a participant -> AIM_POWER "EndOfTurnAim" (3) on the owner.
// Applier = the owner, no card source, both times. Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class Storyteller : RelicModel
{
    public const string RelicId = "STORYTELLER";

    public const string EndOfTurnAimKey = "EndOfTurnAim";

    public const decimal BaseAim = 12m;

    public const decimal EndOfTurnAim = 3m;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Starter;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AimPower>(BaseAim),
        new PowerVar<AimPower>(EndOfTurnAimKey, EndOfTurnAim)
    };

    public override void AfterRoomEntered(RunState rs, AbstractRoom room)
    {
        if (room is not CombatRoom)
        {
            return;
        }
        var cs = rs.Combat ?? throw new InvalidOperationException("Storyteller.AfterRoomEntered: combat room without combat state");
        PowerCmd.Apply<AimPower>(cs, Owner, DynamicVars[nameof(AimPower)].BaseValue, Owner, null);
    }

    public override void BeforeSideTurnEnd(CombatState cs, CombatSide side, IReadOnlyList<CreatureState> participants)
    {
        if (!CombatStatus.ContainsById(participants, Owner))
        {
            return;
        }
        PowerCmd.Apply<AimPower>(cs, Owner, DynamicVars[EndOfTurnAimKey].BaseValue, Owner, null);
    }
}

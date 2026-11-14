namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0 (the Fool's starter relic, batch C3). Ported from output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/SongBow.cs
// (108 lines), read through decompiled-d009478a Models.Relics/SongBow.cs. Starter (:89). Vars (:91): PowerVar<AimPower>(6) (key
// "AimPower"). AfterRoomEntered (:96, state machine :54-57): a CombatRoom -> AIM_POWER 6 on the owner, applier = the owner, no card
// source. TOUCH_OF_OROBAS upgrades it to STORYTELLER (Relics/Defs/TouchOfOrobas.cs). Flash and hover tips are UI.
[VersionExclusive("0.113.0")]
public sealed class SongBow : RelicModel
{
    public const string RelicId = "SONG_BOW";

    public const decimal BaseAim = 6m;

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Starter;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new PowerVar<AimPower>(BaseAim)
    };

    public override void AfterRoomEntered(RunState rs, AbstractRoom room)
    {
        if (room is not CombatRoom)
        {
            return;
        }
        var cs = rs.Combat ?? throw new InvalidOperationException("SongBow.AfterRoomEntered: combat room without combat state");
        PowerCmd.Apply<AimPower>(cs, Owner, DynamicVars[nameof(AimPower)].BaseValue, Owner, null);
    }
}

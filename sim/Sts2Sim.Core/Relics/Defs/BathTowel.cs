namespace Sts2Sim.Core.Relics;

// v0.113.0 (new): Models.Relics/BathTowel.cs:15. Event relic (ThermaeNonupeipe).
public sealed class BathTowel : RelicModel
{
    public const string RelicId = "BATH_TOWEL";

    public override string Id => RelicId;

    public override RelicRarity Rarity => RelicRarity.Event;

    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new HealVar(8m)
    };

    // Models.Relics/BathTowel.cs:92 (state machine :52-55): heal on the owner's first turn
    public override void AfterPlayerTurnStartLate(CombatState cs, PlayerState player)
    {
        if (!ReferenceEquals(player, Owner) || Owner.TurnNumber > 1)
        {
            return;
        }
        CreatureCmd.Heal(cs, Owner, DynamicVars.Heal.IntValue);
    }
}

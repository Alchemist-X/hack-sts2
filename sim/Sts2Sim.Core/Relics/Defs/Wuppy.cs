using Sts2Sim.Core.Registry;

namespace Sts2Sim.Core.Relics;

// NEW in v0.113.0: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Relics/Wuppy.cs. Event relic given by WUPPY_IN_TROUBLE
// (HELP_IMMEDIATELY: MaxHp 60, BE_CAUTIOUS: MaxHp 30). The pet WUPPY (Monsters/Defs/Wuppy.cs) is summoned before every combat
// with WUPPYS_LOYALTY_POWER (powered attacks aimed at the owner hit the pet first), the relic's MaxHp and the relic's CurrentHp,
// and every HP change of that pet is written back to CurrentHp (:436-444), so the pet's HP carries over between combats. A pet
// at 0 HP is summoned dead (and stays dead: nothing in the game heals it in combat); the only revival is the RESTORE rest-site
// option (Entities.RestSite/RestoreRestSiteOption.cs), which this relic adds at every rest site of its owner (:446-458).
[VersionExclusive("0.113.0")]
public sealed class Wuppy : RelicModel
{
    public const string RelicId = "WUPPY";

    // Models.Relics/Wuppy.cs:307-309
    public const int WeakHp = 30;

    public const int StrongHp = 60;

    public const string PetMonsterId = Monsters.Wuppy.MonsterIdEntry;

    // :311
    public const string CurrentHpVarKey = "CurrentHp";

    private bool _currentHpSet;

    private int _currentHp;

    private int _maxHp;

    public override string Id => RelicId;

    // :321-327
    public override bool ShowCounter => true;

    public override int DisplayAmount => CurrentHp;

    public override RelicRarity Rarity => RelicRarity.Event;

    public override bool AddsPet => true;

    // :345-349
    protected override IEnumerable<DynamicVar> CanonicalVars => new DynamicVar[]
    {
        new MaxHpVar(0m),
        new DynamicVar(CurrentHpVarKey, 0m)
    };

    // [SavedProperty] CurrentHp (:351-367): a Disabled status at 0 HP is the UI's "dead pet" look.
    public int CurrentHp
    {
        get => _currentHp;
        set
        {
            _currentHp = value;
            _currentHpSet = true;
            DynamicVars[CurrentHpVarKey].BaseValue = value;
            Status = _currentHp == 0 ? RelicStatus.Disabled : RelicStatus.Normal;
        }
    }

    // [SavedProperty] MaxHp (:369-382)
    public int MaxHp
    {
        get => _maxHp;
        set
        {
            _maxHp = value;
            DynamicVars.MaxHp.BaseValue = value;
        }
    }

    /// <summary>
    /// The game holds the pet creature (<c>CombatWuppy</c>, :384-395); the sim holds its combat id so run and combat clones stay
    /// independent. <see cref="PowerModel.NoCreature"/> before the first summon.
    /// </summary>
    public int CombatWuppyId { get; private set; } = PowerModel.NoCreature;

    // :397-408 (state machine :37-91)
    public override void AfterObtained(RunState rs)
    {
        if (MaxHp == 0)
        {
            MaxHp = StrongHp;
        }
        if (!_currentHpSet)
        {
            CurrentHp = MaxHp;
        }
        // :66 Owner.RunState.CurrentRoom is CombatRoom. The relic only comes from an event (no combat room), so this branch is
        // reachable only through an obtain inside a running combat; the sim needs the combat to be live to add a creature.
        if (RoomStack.CurrentRoom(rs) is CombatRoom && rs.Combat is { IsInProgress: true } cs)
        {
            SummonPet(cs);
        }
    }

    // :410-421 (state machine :112-153)
    public override void BeforeCombatStart(RunState rs)
    {
        SummonPet(rs.Combat ?? throw new InvalidOperationException(RelicId + ".BeforeCombatStart without combat"));
    }

    // :423-434 (state machine :178-298): CreateCreature(Wuppy, owner side) -> PowerCmd.Apply<WuppysLoyaltyPower>(1) ->
    // SetMaxHp(MaxHp) -> SetCurrentHp(CurrentHp) -> PlayerCmd.AddPet. The game's creature already has a CombatState after
    // CreateCreature (Combat/CombatState.cs:723-745 AttachCreature), so the power lands before the pet joins the side; the sim
    // only lets attached creatures receive powers (CombatStatus.CanReceivePowers), so the pet is added first and then given
    // the power and its HP. Same end state; a 0-HP pet dies on SetCurrentHp in both (game: Commands/CreatureCmd.cs:3438-3470).
    private void SummonPet(CombatState cs)
    {
        var def = MonsterRegistry.Get(PetMonsterId);
        var pet = MonsterSpawner.CreateCreature(cs, def, Owner.Side, null);
        CombatWuppyId = pet.CombatId;
        PlayerCmd.AddPet(cs, pet, Owner);
        PowerCmd.Apply<WuppysLoyaltyPower>(cs, pet, 1m, null, null);
        CreatureCmd.SetMaxHp(cs, pet, MaxHp);
        CreatureCmd.SetCurrentHp(cs, pet, CurrentHp);
    }

    /// <summary>True for this relic's summoned pet (the combat id is reused by later combats, so the monster and owner are checked too).</summary>
    public bool IsCombatWuppy(CreatureState creature)
        => creature is MonsterState monster
            && monster.CombatId == CombatWuppyId
            && monster.MonsterId == PetMonsterId
            && monster.PetOwnerId == Owner.CombatId;

    // :436-444
    public override void AfterCurrentHpChanged(RunState rs, CreatureState creature, decimal delta)
    {
        if (!IsCombatWuppy(creature))
        {
            return;
        }
        CurrentHp = creature.CurrentHp;
    }

    // :446-458
    public override bool TryModifyRestSiteOptions(RunState rs, PlayerState player, ICollection<RestSiteOption> options)
    {
        if (!ReferenceEquals(player, Owner))
        {
            return false;
        }
        if (options.Any(o => o is RestoreRestSiteOption))
        {
            return false;
        }
        options.Add(new RestoreRestSiteOption(Owner));
        return true;
    }

    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        w.WriteInt32(_currentHp);
        w.WriteInt32(_maxHp);
        w.WriteBool(_currentHpSet);
        w.WriteInt32(CombatWuppyId);
    }
}

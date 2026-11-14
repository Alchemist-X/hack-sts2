namespace Sts2Sim.Core.Relics;

public sealed class Byrdpip : RelicModel
{
    public const string RelicId = "BYRDPIP";

    public const string PetMonsterId = "BYRDPIP";

    public const string ByrdonisEggCardId = "BYRDONIS_EGG";

    public const string ByrdSwoopCardId = "BYRD_SWOOP";

    // v0.113.0 Models.Relics/Byrdpip.cs:278 playsToEvolve
    public const int PlaysToEvolve = 6;

    private int _swoopsPlayed;

    public override string Id => RelicId;

    public override bool AddsPet => true;

    public override RelicRarity Rarity => RelicRarity.Event;

    public override bool HasUponPickupEffect => true;

    public override bool SpawnsPets => true;

    // v0.113.0 Models.Relics/Byrdpip.cs:292-294 (v0.111.0: no counter). The relic has no run reference, so the v0.113.0 rules
    // are latched by the hooks that see the run (TracksSwoops); a v0.111.0 Byrdpip never latches and keeps no counter.
    public override bool ShowCounter => TracksSwoops;

    public override int DisplayAmount => TracksSwoops ? Math.Min(SwoopsPlayed, PlaysToEvolve) : 0;

    // [SavedProperty] Skin (Models.Relics/Byrdpip.cs): cosmetic pet skin ("version1".."version4"), held so saves import it.
    public string Skin { get; set; } = "version1";

    /// <summary>True once a hook saw v0.113.0 rules (swoop counter, EVOLVE). Never set on a v0.111.0 run.</summary>
    public bool TracksSwoops { get; private set; }

    // [SavedProperty] SwoopsPlayed (v0.113.0 Models.Relics/Byrdpip.cs:312-325); Status Active once it reaches 6 (:389-393).
    public int SwoopsPlayed
    {
        get => _swoopsPlayed;
        set
        {
            _swoopsPlayed = value;
            if (value != 0)
            {
                TracksSwoops = true;
            }
            Status = _swoopsPlayed >= PlaysToEvolve ? RelicStatus.Active : RelicStatus.Normal;
        }
    }

    private void Latch(bool v0113)
    {
        if (v0113)
        {
            TracksSwoops = true;
        }
    }

    public override void AfterObtained(RunState rs)
    {
        Latch(rs.IsV0113);
        var cs = rs.Combat;
        bool inProgress = cs != null && cs.IsInProgress;
        var eggs = Owner.Deck.Where(c => c.Id == ByrdonisEggCardId).ToList();
        if (inProgress)
        {
            eggs.AddRange(Owner.AllPiles.SelectMany(p => p.Cards).Where(c => c.Id == ByrdonisEggCardId));
        }
        foreach (var egg in eggs)
        {
            if (cs == null)
            {
                CardCmd.TransformTo(rs, egg, ByrdSwoopCardId);
                continue;
            }
            CardCmd.TransformTo(cs, egg, ByrdSwoopCardId);
        }
        if (inProgress)
        {
            SummonPet(cs!);
        }
    }

    public override void BeforeCombatStart(RunState rs)
    {
        Latch(rs.IsV0113);
        SummonPet(rs.Combat ?? throw new InvalidOperationException(RelicId + ".BeforeCombatStart without combat"));
    }

    // v0.113.0 Models.Relics/Byrdpip.cs:357-373: each BYRD_SWOOP its owner plays counts, up to 6. v0.111.0: no override.
    public override void AfterCardPlayed(CombatState cs, CardPlay cardPlay)
    {
        if (!cs.IsV0113)
        {
            return;
        }
        Latch(true);
        var card = cardPlay.Card;
        if (card.Id != ByrdSwoopCardId)
        {
            return;
        }
        if (!card.HasOwner || !ReferenceEquals(card.Owner, Owner))
        {
            return;
        }
        if (SwoopsPlayed >= PlaysToEvolve)
        {
            return;
        }
        SwoopsPlayed++;
    }

    // v0.113.0 Models.Relics/Byrdpip.cs:375-387: the EVOLVE option once 6 swoops were played. v0.111.0: no override.
    public override bool TryModifyRestSiteOptions(RunState rs, PlayerState player, ICollection<RestSiteOption> options)
    {
        if (!rs.IsV0113)
        {
            return false;
        }
        Latch(true);
        if (!ReferenceEquals(player, Owner))
        {
            return false;
        }
        if (SwoopsPlayed < PlaysToEvolve)
        {
            return false;
        }
        options.Add(new EvolveRestSiteOption(player));
        return true;
    }

    private void SummonPet(CombatState cs)
    {
        if (!MonsterRegistry.TryGet(PetMonsterId, out var def))
        {
            return;
        }
        PlayerCmd.AddPet(cs, Owner, def);
    }

    // v0.111.0 Byrdpip writes no extra state (hashes unchanged); the v0.113.0 counter is written once the rules are latched.
    protected override void WriteExtraCanonical(CanonicalWriter w)
    {
        if (TracksSwoops)
        {
            w.WriteInt32(_swoopsPlayed);
        }
    }
}

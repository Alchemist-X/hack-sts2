namespace Sts2Sim.Core.Run;

// NEW in v0.113.0 (Underdocks event list): output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Models.Events/WuppyInTrouble.cs.
// Shared event. Not allowed for a player with an event pet (or at 0 HP). HpLoss = 5% of current HP (CalculateVars).
// HELP_IMMEDIATELY: Injury into the deck, then Wuppy (pet relic) with MaxHp 60. BE_CAUTIOUS: HpLoss unblockable unpowered
// damage, then Wuppy with MaxHp 30. IGNORE: one random potion of the character + shared pools on PlayerRng.Rewards.
[VersionExclusive("0.113.0")]
public sealed class WuppyInTrouble : EventModel
{
    public const string EventId = "WUPPY_IN_TROUBLE";

    public const int ImmediateWuppyHp = 60;

    public const int CautiousWuppyHp = 30;

    public const decimal HpLossFraction = 0.05m;

    public const string WuppyRelicId = "WUPPY";

    public const string InjuryId = "INJURY";

    private decimal _hpLoss;

    public override string Id => EventId;

    public override bool IsShared => true;

    /// <summary>BE_CAUTIOUS damage ({HpLoss} in its text).</summary>
    public decimal HpLoss => _hpLoss;

    private static decimal GetHpLoss(PlayerState player) => player.CurrentHp * HpLossFraction;

    public override bool IsAllowed(RunState rs)
    {
        foreach (var player in rs.Players)
        {
            if (player.CurrentHp <= GetHpLoss(player))
            {
                return false;
            }
            if (EventsV0113Support.HasEventPet(player))
            {
                return false;
            }
        }
        return true;
    }

    public override void CalculateVars(RunState rs)
    {
        _hpLoss = GetHpLoss(EventKit3456.OwnerOf(this));
    }

    protected override IReadOnlyList<EventOption> GenerateInitialOptions(RunState rs) => new[]
    {
        new EventOption("WUPPY_IN_TROUBLE.pages.INITIAL.options.HELP_IMMEDIATELY", HelpImmediately),
        new EventOption("WUPPY_IN_TROUBLE.pages.INITIAL.options.BE_CAUTIOUS", BeCautious),
        new EventOption("WUPPY_IN_TROUBLE.pages.INITIAL.options.IGNORE", Ignore)
    };

    private void HelpImmediately(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        Events121Support.AddCardToDeck(rs, InjuryId, owner);
        ObtainWuppy(rs, owner, ImmediateWuppyHp);
        SetEventFinished("WUPPY_IN_TROUBLE.pages.HELP_IMMEDIATELY.description");
    }

    private void BeCautious(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        Events121Support.Damage(rs, owner, _hpLoss, Events121Support.HpLossProps);
        ObtainWuppy(rs, owner, CautiousWuppyHp);
        SetEventFinished("WUPPY_IN_TROUBLE.pages.BE_CAUTIOUS.description");
    }

    private void Ignore(RunState rs)
    {
        var owner = EventKit3456.OwnerOf(this);
        var items = PotionPools.ForCharacter(owner.CharacterId).GetUnlockedPotions(rs.Unlocks)
            .Concat(PotionPools.Get(PotionPools.SharedPotionPool).GetUnlockedPotions(rs.Unlocks));
        var canonical = RewardRngs.Rewards(owner).NextItem(items);
        if (canonical != null)
        {
            var potion = EventKit3456.CreatePotion(rs, canonical.Id);
            var rewards = new List<Reward>(1);
            if (potion != null)
            {
                rewards.Add(new PotionReward(potion, owner));
            }
            RewardsCmd.OfferCustom(rs, owner, rewards);
        }
        SetEventFinished("WUPPY_IN_TROUBLE.pages.IGNORE.description");
    }

    // WuppyInTrouble.cs (HelpImmediately / BeCautious state machines): (Wuppy)ModelDb.Relic<Wuppy>().ToMutable();
    // wuppy.MaxHp = ImmediateWuppyHp / CautiousWuppyHp; RelicCmd.Obtain (Wuppy.AfterObtained then sets CurrentHp = MaxHp).
    private static void ObtainWuppy(RunState rs, PlayerState owner, int maxHp)
    {
        var wuppy = (Sts2Sim.Core.Relics.Wuppy)RelicRegistry.Create(WuppyRelicId);
        wuppy.MaxHp = maxHp;
        RelicCmd.Obtain(rs, wuppy, owner);
    }

    protected override void WriteEventFields(CanonicalWriter w)
    {
        w.WriteDecimal(_hpLoss);
    }
}

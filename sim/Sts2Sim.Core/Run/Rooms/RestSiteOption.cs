namespace Sts2Sim.Core.Run;

public abstract partial class RestSiteOption
{
    protected RestSiteOption(PlayerState owner)
    {
        Owner = owner;
    }

    public PlayerState Owner { get; protected set; }

    public abstract string OptionId { get; }

    public virtual bool IsEnabled => true;

    public static List<RestSiteOption> Generate(RunState rs, PlayerState player)
    {
        ArgumentNullException.ThrowIfNull(rs);
        ArgumentNullException.ThrowIfNull(player);
        var options = new List<RestSiteOption>(2)
        {
            new HealRestSiteOption(player),
            new SmithRestSiteOption(player),
        };
        if (rs.Players.Count > 1)
        {
            options.Add(new MendRestSiteOption(player));
        }
        Hook.ModifyRestSiteOptions(rs, player, options);
        return options;
    }

    public virtual bool OnSelect(RunState rs) => throw new NotImplementedException($"W2 R4: {GetType().Name}.OnSelect");

    public virtual RestSiteOption CloneFor(PlayerState owner)
    {
        var clone = (RestSiteOption)MemberwiseClone();
        clone.Owner = owner;
        return clone;
    }
}

public sealed class HealRestSiteOption : RestSiteOption
{
    public HealRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "HEAL";

    public static decimal GetBaseHealAmount(CreatureState creature) => creature.MaxHp * 0.3m;

    public static decimal GetHealAmount(RunState rs, PlayerState player) => Hook.ModifyRestSiteHealAmount(rs, player, GetBaseHealAmount(player));

    public override bool OnSelect(RunState rs)
    {
        ExecuteRestSiteHeal(rs, Owner, false);
        return true;
    }

    public static void ExecuteRestSiteHeal(RunState rs, PlayerState player, bool isMimicked)
    {
        ArgumentNullException.ThrowIfNull(rs);
        ArgumentNullException.ThrowIfNull(player);
        CreatureInternals.HealInternal(player, GetHealAmount(rs, player));
        Hook.AfterRestSiteHeal(rs, player, isMimicked);
        var rewards = new List<Reward>();
        Hook.ModifyRestSiteHealRewards(rs, player, rewards, isMimicked);
        RewardsCmd.OfferCustom(rs, player, rewards);
    }
}

public sealed class SmithRestSiteOption : RestSiteOption
{
    public SmithRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "SMITH";

    public int SmithCount { get; set; } = 1;

    public override bool IsEnabled => Owner.Deck.Count(c => c.IsUpgradable) != 0;

    public override bool OnSelect(RunState rs)
    {
        var prefs = new CardSelectorPrefs(CardSelectorPrefs.UpgradeSelectionPrompt, SmithCount)
        {
            Cancelable = true,
            RequireManualConfirmation = true,
        };
        var selection = RoomPrompts.FromDeckForUpgrade(rs, Owner, prefs, RoomPrompts.SmithSite, OptionId);
        if (selection.Count == 0)
        {
            return false;
        }
        for (int i = 0; i < selection.Count; i++)
        {
            CardCmd.Upgrade(null, selection[i]);
        }
        Hook.AfterRestSiteSmith(rs, Owner);
        return true;
    }
}

public sealed class DigRestSiteOption : RestSiteOption
{
    public DigRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "DIG";

    public override bool OnSelect(RunState rs)
    {
        RelicCmd.Obtain(rs, RelicFactory.PullNextRelicFromFront(rs, Owner), Owner);
        return true;
    }
}

public sealed class CookRestSiteOption : RestSiteOption
{
    public const int CardsToRemove = 2;

    public const int MaxHpGain = 5;

    public CookRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "COOK";

    public override bool IsEnabled => Owner.Deck.Count(c => c.IsRemovable) >= CardsToRemove;

    public override bool OnSelect(RunState rs)
    {
        var prefs = new CardSelectorPrefs(CardSelectorPrefs.RemoveSelectionPrompt, CardsToRemove)
        {
            Cancelable = true,
            RequireManualConfirmation = true,
        };
        var selection = RoomPrompts.FromDeckForRemoval(rs, Owner, prefs, RoomPrompts.CookSite, OptionId);
        if (selection.Count == 0)
        {
            return false;
        }
        for (int i = 0; i < selection.Count; i++)
        {
            CardPileCmd.RemoveFromDeck(rs, selection[i]);
        }
        int oldMaxHp = Owner.MaxHp;
        CreatureInternals.SetMaxHpInternal(Owner, Owner.MaxHp + (decimal)MaxHpGain);
        CreatureInternals.HealInternal(Owner, Owner.MaxHp - oldMaxHp);
        return true;
    }
}

public sealed class HatchRestSiteOption : RestSiteOption
{
    public const string ByrdpipId = "BYRDPIP";

    public HatchRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "HATCH";

    public override bool OnSelect(RunState rs)
    {
        RelicCmd.Obtain(rs, ByrdpipId, Owner);
        return true;
    }
}

public sealed class LiftRestSiteOption : RestSiteOption
{
    public LiftRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "LIFT";

    public override bool OnSelect(RunState rs)
    {
        var girya = Owner.GetRelic<Girya>() ?? throw new InvalidOperationException("LiftRestSiteOption.OnSelect: owner has no Girya.");
        girya.TimesLifted++;
        return true;
    }
}

public sealed class KindleRestSiteOption : RestSiteOption
{
    public KindleRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "KINDLE";

    public override bool OnSelect(RunState rs)
    {
        Owner.Relics.OfType<PumpkinCandle>().FirstOrDefault()?.Rekindle();
        return true;
    }
}

public sealed class CloneRestSiteOption : RestSiteOption
{
    public CloneRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "CLONE";

    public override bool OnSelect(RunState rs)
    {
        ArgumentNullException.ThrowIfNull(rs);
        var cards = Owner.Deck.Where(c => c.Enchantment is Sts2Sim.Core.Cards.Enchantments.Clone).ToList();
        foreach (var current in cards)
        {
            CardPileCmd.Add(rs, rs.CloneCard(current), PileType.Deck);
        }
        return true;
    }
}

// NEW in v0.113.0: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Entities.RestSite/EvolveRestSiteOption.cs. Added by the BYRDPIP
// relic once SwoopsPlayed >= 6 (Models.Relics/Byrdpip.cs:375-387, v0.113.0 rules only). OnSelect (:230-275): no Byrdpip -> false;
// else a BYRDINE whose Hair is the Byrdpip's Skin with "version" -> "hair/v" replaces the Byrdpip (RelicCmd.Replace, same relic
// slot); BYRDINE's pickup turns every BYRD_SWOOP of the deck into GOD_BYRD. The evolution screen and waits are presentation.
public sealed class EvolveRestSiteOption : RestSiteOption
{
    public EvolveRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "EVOLVE";

    public override bool OnSelect(RunState rs)
    {
        var byrdpip = Owner.GetRelic<Sts2Sim.Core.Relics.Byrdpip>();
        if (byrdpip == null)
        {
            return false;
        }
        var byrdine = (Byrdine)RelicRegistry.Create(Byrdine.RelicId);
        byrdine.Hair = byrdpip.Skin.Replace("version", "hair/v", StringComparison.Ordinal);
        RelicCmd.Replace(rs, byrdpip, byrdine);
        return true;
    }
}

// NEW in v0.113.0: output/decompiled/v0.113.0/MegaCrit.Sts2.Core.Entities.RestSite/RestoreRestSiteOption.cs. Added by the WUPPY
// relic at every rest site of its owner (Models.Relics/Wuppy.cs:446-458). Enabled while the first Wuppy relic's CurrentHp is
// below its MaxHp (:23-34, a dead pet included); OnSelect sets every owned Wuppy's CurrentHp to MaxHp (:41-60), which is the
// only way a dead Wuppy comes back.
public sealed class RestoreRestSiteOption : RestSiteOption
{
    public RestoreRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "RESTORE";

    public override bool IsEnabled
    {
        get
        {
            var wuppy = Owner.Relics.OfType<Sts2Sim.Core.Relics.Wuppy>().FirstOrDefault();
            if (wuppy == null)
            {
                return false;
            }
            return wuppy.CurrentHp < wuppy.MaxHp;
        }
    }

    public override bool OnSelect(RunState rs)
    {
        foreach (var relic in Owner.Relics)
        {
            if (relic is Sts2Sim.Core.Relics.Wuppy wuppy)
            {
                wuppy.CurrentHp = wuppy.MaxHp;
            }
        }
        return true;
    }
}

public sealed class MendRestSiteOption : RestSiteOption
{
    public MendRestSiteOption(PlayerState owner) : base(owner)
    {
    }

    public override string OptionId => "MEND";

    public override bool OnSelect(RunState rs) => throw new NotSupportedException("MendRestSiteOption is multiplayer-only.");
}

namespace Sts2Sim.Core.Run;

public abstract partial class AncientEventModel : EventModel
{
    public const string UnportedRelicSite = "AncientEventModel.RelicOption: relic def not ported; option kept by id, obtain skipped";

    public const string UnportedRelicSetupSite = "AncientEventModel: relic SetupForPlayer not ported; option treated as eligible";

    private string? _customDonePage;

    public override EventLayoutType LayoutType => EventLayoutType.Ancient;

    public int HealedAmount { get; private set; }

    protected string? CustomDonePage
    {
        get => _customDonePage;
        set => _customDonePage = value;
    }

    protected override void BeforeEventStarted(RunState rs, bool isPreFinished)
    {
        if (!isPreFinished)
        {
            ApplyArrivalHeal(rs);
        }
    }

    protected void ApplyArrivalHeal(RunState rs)
    {
        var player = Owner ?? throw new InvalidOperationException("Ancient event has no owner.");
        if (this is Neow)
        {
            CreatureInternals.SetCurrentHpInternal(player, 0m);
        }
        int oldHp = player.CurrentHp;
        decimal amount = player.MaxHp - player.CurrentHp;
        if (rs.Ascension >= (int)AscensionLevel.WearyTraveler)
        {
            amount *= 0.8m;
        }
        HealOutOfCombat(player, amount);
        HealedAmount = player.CurrentHp - oldHp;
    }

    private static void HealOutOfCombat(PlayerState player, decimal amount)
    {
        CreatureInternals.HealInternal(player, amount);
    }

    protected sealed override IReadOnlyList<EventOption> GenerateInitialOptionsWrapper(RunState rs)
    {
        var player = Owner ?? throw new InvalidOperationException("Ancient event has no owner.");
        if (Hook.ShouldAllowAncient(rs, player, this))
        {
            var generated = new List<EventOption>(GenerateInitialOptions(rs));
            ReplaceNullOptions(generated);
            return generated;
        }
        return new[] { new EventOption("PROCEED", Proceed, disableOnChosen: false, isProceed: true) };
    }

    protected override void SetInitialEventState(RunState rs, bool isPreFinished)
    {
        var options = GenerateInitialOptionsWrapper(rs);
        if (options.Count == 0 || isPreFinished)
        {
            StartPreFinished();
        }
        else
        {
            SetEventState(InitialDescription, options);
        }
    }

    public void StartPreFinished()
    {
        SetEventFinished(CustomDonePage ?? Id + ".pages.DONE.description");
    }

    protected void Done()
    {
        SetEventFinished(CustomDonePage ?? Id + ".pages.DONE.description");
    }

    private void Proceed(RunState rs)
    {
        SetEventFinished("PROCEED.description");
    }

    protected EventOption AncientRelicOption(string relicId, string pageName = InitialPageKey, string? customDonePage = null)
        => AncientRelicOption(relicId, CreateOptionRelic(relicId), pageName, customDonePage);

    protected EventOption AncientRelicOption(string relicId, RelicModel? relic, string pageName = InitialPageKey, string? customDonePage = null)
    {
        var option = RelicOption(relicId, relic, ObtainChosenRelic, pageName);
        option.DonePage = customDonePage;
        return option;
    }

    private void ObtainChosenRelic(RunState rs)
    {
        var option = ChosenOption ?? throw new InvalidOperationException("No chosen option.");
        var player = Owner ?? throw new InvalidOperationException("Ancient event has no owner.");
        var relic = option.Relic;
        if (relic != null)
        {
            RelicCmd.Obtain(rs, relic, player);
        }
        else
        {
            rs.Fidelity.Record(FidelityFlag.ApproximatedRule, UnportedRelicSite + " (" + option.RelicId + ")");
        }
        CustomDonePage = option.DonePage;
        Done();
    }

    /// <summary>v0.113.0 Models/AncientEventModel.cs:352-355: options whose relic is not allowed in this run are dropped.</summary>
    protected static List<EventOption> AllowedOptions(RunState rs, IEnumerable<EventOption> options)
        => options.Where(o => o.RelicId == null || RelicCatalog.IsAllowed(o.RelicId, rs)).ToList();

    private EventOption? TryChooseRandomAllowedOption(RunState rs, IEnumerable<EventOption> options)
    {
        // v0.113.0 Models/AncientEventModel.cs:357-365.
        List<EventOption> allowed = AllowedOptions(rs, options);
        if (allowed.Count != 0)
        {
            var rng = Rng ?? throw new InvalidOperationException($"{Id} has no rng.");
            return rng.NextItem((IEnumerable<EventOption>)allowed);
        }
        return null;
    }

    /// <summary>
    /// v0.113.0 Models/AncientEventModel.cs:367-433 (Vakuu, Tezcatara, Orobas, Pael): one random allowed option per pool,
    /// then, while fewer than three, random allowed options from the three pools together (minus those taken). An empty
    /// or short result is only logged by the game (Log.Error) and returned as is.
    /// </summary>
    protected List<EventOption> GetOptionsFromThreePools(RunState rs, List<EventOption> pool1, List<EventOption> pool2, List<EventOption> pool3)
    {
        var chosen = new List<EventOption>();
        EventOption? first = TryChooseRandomAllowedOption(rs, pool1);
        EventOption? second = TryChooseRandomAllowedOption(rs, pool2);
        EventOption? third = TryChooseRandomAllowedOption(rs, pool3);
        if (first != null)
        {
            chosen.Add(first);
        }
        if (second != null)
        {
            chosen.Add(second);
        }
        if (third != null)
        {
            chosen.Add(third);
        }
        if (chosen.Count < 3)
        {
            var rest = new List<EventOption>(pool1.Count + pool2.Count + pool3.Count);
            rest.AddRange(pool1);
            rest.AddRange(pool2);
            rest.AddRange(pool3);
            foreach (var option in chosen)
            {
                rest.Remove(option);
            }
            while (chosen.Count < 3)
            {
                EventOption? extra = TryChooseRandomAllowedOption(rs, rest);
                if (extra == null)
                {
                    break;
                }
                chosen.Add(extra);
                rest.Remove(extra);
            }
        }
        return chosen;
    }

    protected static bool SetupRelicForPlayer(RunState rs, PlayerState player, RelicModel? relic, string relicId)
    {
        if (relic is IEventRelicSetup setup)
        {
            return setup.SetupForPlayer(rs, player);
        }
        rs.Fidelity.Record(FidelityFlag.ApproximatedRule, UnportedRelicSetupSite + " (" + relicId + ")");
        return true;
    }

    protected override void WriteEventFields(CanonicalWriter w)
    {
        w.WriteTag(EventsCanonicalTags.AncientEvent);
        w.WriteInt32(HealedAmount);
        w.WriteString(_customDonePage);
        WriteAncientFields(w);
    }

    protected virtual void WriteAncientFields(CanonicalWriter w)
    {
    }
}

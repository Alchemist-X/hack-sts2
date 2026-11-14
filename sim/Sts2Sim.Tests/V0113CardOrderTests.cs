using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Cards.Afflictions;
using Sts2Sim.Core.Cards.Enchantments;
using Sts2Sim.Core.Combat.Loop;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;

namespace Sts2Sim.Tests;

/// <summary>
/// v0.113.0 card ordering and card-identity rules (CARD-01 CompareTo tie-breakers, CARD-02 keywords that survive a
/// Downgrade, CARD-03 the clone of a dupe), each next to the v0.111.0 behaviour it replaces.
/// </summary>
public static class V0113CardOrderTests
{
    private const string Strike = "STRIKE_SILENT";

    private static CombatState NewCombat(string version)
    {
        var player = new PlayerState(0, "SILENT", 70, 70, 3);
        var rs = RunState.CreateStandalone(player, new RunRngSet(new Rng(4242UL)), 10);
        rs.Config = new RunConfig("CARD_ORDER", "SILENT", 10) { GameVersion = version };
        var cs = new CombatState(rs, player, "CARD_ORDER_TEST") { IsInProgress = true };
        cs.Monsters.Add(new MonsterState(1, MonsterRegistry.Get(MonsterRegistry.AllIds[0]), 50, 50, null, null));
        cs.NextCreatureId = 2;
        return cs;
    }

    private static CardInstance Owned(CombatState cs, string id)
    {
        var card = CardInstance.Create(cs, id);
        card.AttachTo(cs.Player);
        return card;
    }

    private static CardInstance Enchanted(CombatState cs, EnchantmentModel enchantment)
    {
        var card = Owned(cs, Strike);
        card.EnchantInternal(enchantment, 1m);
        return card;
    }

    // ------------------------------------------------------------------------------------------- CARD-01 comparator

    public static void Test_V0113CardOrder_CompareToTieBreakers()
    {
        var cs = NewCombat(GameVersions.V0113);
        var plain = Owned(cs, Strike);
        var adroit = Enchanted(cs, new Adroit());
        var glam = Enchanted(cs, new Glam());
        int Cmp(CardInstance a, CardInstance b) => CardPileCmd.ShuffleOrder(cs)(a, b);

        // enchantment id: null first, then the entry ordinal (Models/ModelId.cs:71-91)
        Assert.True(Cmp(plain, adroit) < 0, "no enchantment sorts before an enchantment");
        Assert.True(Cmp(adroit, plain) > 0);
        Assert.True(Cmp(adroit, glam) < 0, "ADROIT before GLAM (ordinal)");

        // affliction id: null first (Models/CardModel.cs:3919)
        var afflicted = Owned(cs, Strike);
        afflicted.AfflictInternal(AfflictionRegistryFirst(), 1m);
        Assert.True(Cmp(plain, afflicted) < 0, "no affliction sorts before an affliction");

        // resolved energy cost (Entities.Cards/CardEnergyCost.cs:125-132)
        var free = Owned(cs, Strike);
        free.EnergyCost.SetThisCombat(0);
        Assert.True(Cmp(free, plain) < 0, "cost 0 before cost 1");

        // BaseReplayCount
        var replayed = Owned(cs, Strike);
        replayed.BaseReplayCount = 1;
        Assert.True(Cmp(plain, replayed) < 0, "fewer replays first");

        // dynamic var BaseValue
        var grown = Owned(cs, Strike);
        grown.Vars.Damage.BaseValue += 3m;
        Assert.True(Cmp(plain, grown) < 0, "lower Damage BaseValue first");

        Assert.Equal(0, Cmp(plain, Owned(cs, Strike)), "fully equal copies compare equal");
        Assert.True(Cmp(Owned(cs, "DEFEND_SILENT"), grown) < 0, "the id still decides first");

        // v0.111.0 (and the parameterless CompareTo / CompareForShuffle): id and upgrade level only.
        var old = NewCombat(GameVersions.V0111);
        Assert.Equal(0, CardPileCmd.ShuffleOrder(old)(plain, glam), "v0.111.0: an enchanted copy ties");
        Assert.Equal(0, CardPileCmd.ShuffleOrder(old)(plain, grown), "v0.111.0: a grown copy ties");
        Assert.Equal(0, CardPileCmd.CompareForShuffle(plain, free));
        Assert.Equal(0, plain.CompareTo(replayed));
    }

    private static AfflictionModel AfflictionRegistryFirst() => new Bound();

    public static void Test_V0113CardOrder_XCostComparesCapturedValue()
    {
        var cs = NewCombat(GameVersions.V0113);
        var xId = CardRegistry.AllIds.First(id => CardRegistry.Get(id) is { CostsX: true } d && d is not UnportedCardDef);
        var a = Owned(cs, xId);
        var b = Owned(cs, xId);
        a.EnergyCost.CapturedXValue = 3;
        b.EnergyCost.CapturedXValue = 1;
        Assert.True(CardPileCmd.ShuffleOrder(cs)(b, a) < 0, "X cost: the captured X value is the resolved cost");
    }

    public static void Test_V0113CardOrder_OutOfCombatOrderUsesRunVersion()
    {
        var updated = NewCombat(GameVersions.V0113).Run;
        var old = NewCombat(GameVersions.V0111).Run;
        var cs = NewCombat(GameVersions.V0113);
        var plain = Owned(cs, Strike);
        var glam = Enchanted(cs, new Glam());
        Assert.True(CardPileCmd.ShuffleOrder(updated)(plain, glam) < 0, "v0.113.0 relic / event picks sort by enchantment");
        Assert.Equal(0, CardPileCmd.ShuffleOrder(old)(plain, glam), "v0.111.0 relic / event picks tie");
    }

    public static void Test_V0113CardOrder_RepeatToHitCountMapMatchesVarSets()
    {
        // The sim carries the game's HitCountVar as "Repeat" on these cards; if a card is re-ported with "HitCount", the
        // map must drop it (a stale entry is harmless but hides the audit trail).
        foreach (var id in CardInstance.RepeatVarIsGameHitCount)
        {
            var vars = CardRegistry.Get(id).CreateVars();
            Assert.True(vars.ContainsKey(RepeatVar.DefaultName), id + " still carries Repeat");
            Assert.False(vars.ContainsKey(CardInstance.HitCountGameKey), id + " has no HitCount key");
        }
    }

    private static (List<CardInstance> discard, CombatState cs) ReshuffleSetup(string version)
    {
        var cs = NewCombat(version);
        var glam = Enchanted(cs, new Glam());
        var adroit = Enchanted(cs, new Adroit());
        var plain = Owned(cs, Strike);
        var discard = new List<CardInstance> { glam, adroit, plain };
        cs.Player.DiscardPile.MutableCards.AddRange(discard);
        return (discard, cs);
    }

    public static void Test_V0113CardOrder_DiscardReshuffleSortsCopiesByEnchantment()
    {
        // v0.113.0 Commands/CardPileCmd.cs:2842 -> Extensions/ListExtensions.cs:10-19: sort with CardModel.CompareTo, then
        // UnstableShuffle. Plain < ADROIT < GLAM before the shuffle.
        var (discard, cs) = ReshuffleSetup(GameVersions.V0113);
        var rng = cs.Rng.Shuffle.DeepClone();
        var expected = new List<CardInstance> { discard[2], discard[1], discard[0] }.UnstableShuffle(rng);
        CardPileCmd.Shuffle(cs, cs.Player);
        Assert.SequenceEqual(expected, cs.Player.DrawPile.Cards, "v0.113.0 draw order");
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113CardOrder_DiscardReshuffleKeepsInputOrderOnV0111()
    {
        // v0.111.0: three copies of one card at one level tie, and List.Sort keeps a 3-element tie in input order.
        var (discard, cs) = ReshuffleSetup(GameVersions.V0111);
        var rng = cs.Rng.Shuffle.DeepClone();
        var expected = new List<CardInstance>(discard).UnstableShuffle(rng);
        CardPileCmd.Shuffle(cs, cs.Player);
        Assert.SequenceEqual(expected, cs.Player.DrawPile.Cards, "v0.111.0 draw order");
    }

    // ------------------------------------------------------------------------------------------- CARD-02 downgrade

    public static void Test_V0113CardOrder_DowngradeKeepsKeywordsChangedFromOutside()
    {
        var cs = NewCombat(GameVersions.V0113);
        // AFTERIMAGE gains Innate in OnUpgrade: that change is not "from outside" and is undone by the downgrade.
        var afterimage = Owned(cs, "AFTERIMAGE");
        afterimage.AddKeyword(CardKeyword.Retain);
        afterimage.Upgrade();
        Assert.True(afterimage.HasKeyword(CardKeyword.Innate));
        Assert.Equal(0, afterimage.KeywordsAddedFromOutside & CardKeywordSet.BitOf(CardKeyword.Innate), "OnUpgrade keywords are not recorded");
        var clone = afterimage.CloneForCombat(cs.AllocateCardInstanceId());
        CardCmd.Downgrade(cs, afterimage);
        Assert.True(afterimage.HasKeyword(CardKeyword.Retain), "v0.113.0: Retain added from outside survives");
        Assert.False(afterimage.HasKeyword(CardKeyword.Innate), "the upgrade's Innate is gone");
        CardCmd.Downgrade(cs, clone);
        Assert.True(clone.HasKeyword(CardKeyword.Retain), "a clone carries the record (Models/CardModel.cs:2999-3027)");

        // PIERCING_WAIL: canonical Exhaust removed by an effect stays removed.
        var wail = Owned(cs, "PIERCING_WAIL");
        Assert.True(wail.HasKeyword(CardKeyword.Exhaust));
        wail.RemoveKeyword(CardKeyword.Exhaust);
        wail.Upgrade();
        CardCmd.Downgrade(cs, wail);
        Assert.False(wail.HasKeyword(CardKeyword.Exhaust), "v0.113.0: an Exhaust removed from outside stays removed");

        // An outside add then remove cancels out.
        var toggled = Owned(cs, "AFTERIMAGE");
        toggled.AddKeyword(CardKeyword.Retain);
        toggled.RemoveKeyword(CardKeyword.Retain);
        toggled.Upgrade();
        CardCmd.Downgrade(cs, toggled);
        Assert.False(toggled.HasKeyword(CardKeyword.Retain));
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113CardOrder_DowngradeResetsKeywordsOnV0111()
    {
        var cs = NewCombat(GameVersions.V0111);
        var afterimage = Owned(cs, "AFTERIMAGE");
        afterimage.AddKeyword(CardKeyword.Retain);
        afterimage.Upgrade();
        CardCmd.Downgrade(cs, afterimage);
        Assert.False(afterimage.HasKeyword(CardKeyword.Retain), "v0.111.0: the downgrade resets keywords to the canonical set");
        var wail = Owned(cs, "PIERCING_WAIL");
        wail.RemoveKeyword(CardKeyword.Exhaust);
        wail.Upgrade();
        CardCmd.Downgrade(cs, wail);
        Assert.True(wail.HasKeyword(CardKeyword.Exhaust), "v0.111.0: canonical Exhaust is back");
        // Run-level callers (events) pass the run's version explicitly.
        var deckCard = Owned(cs, "AFTERIMAGE");
        deckCard.AddKeyword(CardKeyword.Retain);
        deckCard.Upgrade();
        CardCmd.Downgrade(null, deckCard, v0113: true);
        Assert.True(deckCard.HasKeyword(CardKeyword.Retain), "the explicit version wins over the scope");
    }

    // ------------------------------------------------------------------------------------------- CARD-03 clone of a dupe

    private static (CardInstance original, CardInstance dupe) Dupe(CombatState cs)
    {
        var original = Owned(cs, Strike);
        original.AddKeyword(CardKeyword.Exhaust);
        cs.Player.Hand.MutableCards.Add(original);
        var dupe = HistoryCourse.CreateDupe(cs, original);
        Assert.True(dupe.IsDupe);
        Assert.False(dupe.HasKeyword(CardKeyword.Exhaust), "a dupe drops Exhaust");
        Assert.Equal(original.InstanceId, dupe.DupeOfInstanceId);
        return (original, dupe);
    }

    public static void Test_V0113CardOrder_CloneOfDupeClonesTheOriginal()
    {
        var cs = NewCombat(GameVersions.V0113);
        var (original, dupe) = Dupe(cs);
        original.Vars.Damage.BaseValue += 2m;
        var clone = dupe.CreateClone(cs);
        Assert.True(clone.IsClone);
        Assert.False(clone.IsDupe, "v0.113.0: the clone of a dupe is a clone of the original (Models/CardModel.cs:3819-3825)");
        Assert.True(clone.HasKeyword(CardKeyword.Exhaust), "it keeps the original's Exhaust");
        Assert.Equal(original.Vars.Damage.BaseValue, clone.Vars.Damage.BaseValue, "it copies the original's current state");
        Assert.Equal(CardInstance.NoDupeSource, clone.DupeOfInstanceId);

        // The original has left every pile: the sim clones the dupe as a non-dupe and flags the approximation.
        cs.Player.Hand.MutableCards.Remove(original);
        var standIn = dupe.CreateClone(cs);
        Assert.False(standIn.IsDupe);
        Assert.True(cs.Run.Fidelity.Contains(FidelityFlag.ApproximatedRule, CardInstance.DupeSourceGoneSite));
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113CardOrder_CloneOfDupeIsADupeOnV0111()
    {
        var cs = NewCombat(GameVersions.V0111);
        var (_, dupe) = Dupe(cs);
        var clone = dupe.CreateClone(cs);
        Assert.True(clone.IsDupe, "v0.111.0: the clone of a dupe is a dupe");
        Assert.False(clone.HasKeyword(CardKeyword.Exhaust));
    }

    // ------------------------------------------------------------------------------------------- canonical bytes

    private static byte[] Bytes(CardInstance card)
    {
        var w = new CanonicalWriter();
        card.WriteCanonical(w);
        return w.ToArray();
    }

    [RulesVersion("0.111.0")]
    public static void Test_V0113CardOrder_CanonicalUnchangedOnV0111()
    {
        var cs = NewCombat(GameVersions.V0111);
        var plain = Owned(cs, Strike);
        var recorded = plain.CloneFor(cs.Player);
        recorded.AddKeyword(CardKeyword.Retain);
        var direct = plain.CloneFor(cs.Player);
        direct.KeywordMask |= CardKeywordSet.BitOf(CardKeyword.Retain);
        Assert.SequenceEqual(Bytes(direct), Bytes(recorded), "v0.111.0: the outside-keyword record is not hashed");
    }

    public static void Test_V0113CardOrder_CanonicalCarriesIdentityOnV0113()
    {
        var cs = NewCombat(GameVersions.V0113);
        var plain = Owned(cs, Strike);
        var recorded = plain.CloneFor(cs.Player);
        recorded.AddKeyword(CardKeyword.Retain);
        var direct = plain.CloneFor(cs.Player);
        direct.KeywordMask |= CardKeywordSet.BitOf(CardKeyword.Retain);
        Assert.False(Bytes(recorded).AsSpan().SequenceEqual(Bytes(direct)), "v0.113.0: the record is part of the state");
        Assert.SequenceEqual(Bytes(plain), Bytes(plain.CloneFor(cs.Player)), "a card without a record hashes as before");
    }

    /// <summary>Audit helper: with STS2_VARKEYS_OUT set, writes "CARD_ID\tClass\tkey:VarType,..." for every registered card.</summary>
    public static void Test_V0113CardOrder_DumpVarKeysWhenAsked()
    {
        var path = Environment.GetEnvironmentVariable("STS2_VARKEYS_OUT");
        if (string.IsNullOrEmpty(path))
        {
            return;
        }
        var lines = new List<string>();
        foreach (var id in CardRegistry.AllIds)
        {
            var def = CardRegistry.Get(id);
            if (def is UnportedCardDef)
            {
                continue;
            }
            var vars = def.CreateVars();
            lines.Add(id + "\t" + def.GetType().Name + "\t" + string.Join(",", vars.All.Select(v => v.Name + ":" + v.GetType().Name)));
        }
        File.WriteAllLines(path, lines);
    }
}

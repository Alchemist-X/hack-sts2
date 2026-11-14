using System.Text.Json.Nodes;
using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Registry;
using Sts2Sim.Diff;
using Sts2Sim.Diff.V2;

namespace Sts2Sim.Tests;

/// <summary>
/// Act-2 fidelity work (docs/act2-fidelity-2026-11-14.md): v0.113.0 rule edits that ran unconditionally on the v0.111.0
/// replay path, and the G3 harness rules that let the old recordings reach Act 2. Each case names the recording that
/// diverged before the fix; the rule sources are the two decompiled trees (v0.111.0 rule truth, v0.113.0 current).
/// </summary>
public static class Act2FidelityTests
{
    private static IReadOnlyList<string> Deck() => Enumerable.Repeat(StrikeSilent.CardId, 5).Concat(Enumerable.Repeat(DefendSilent.CardId, 5)).ToList();

    // ---- version gates (v0.113.0 values on the current path, v0.111.0 values on the old-recording path) ------------

    public static void Test_Act2Fidelity_TunnelerFromBelowByRulesVersion()
    {
        // v0.113.0 Models.Monsters/Tunneler.cs:523,543 FROM_BELOW 24 / 28 (A9); v0.111.0 BELOW 23 / 26.
        // PLRUV49CRFQW floor 20 TUNNELER_WEAK (A8) recorded 23.
        var now = CombatSim.Create(7, Deck(), TunnelerWeak.EncounterIdEntry, 10, 70, 70);
        Assert.Equal(28, Tunneler.FromBelowDamage(now.State));
        using (GameVersions.Use(GameVersions.V0111))
        {
            var old = CombatSim.Create(7, Deck(), TunnelerWeak.EncounterIdEntry, 10, 70, 70);
            Assert.Equal(26, Tunneler.FromBelowDamage(old.State));
            var a8 = CombatSim.Create(7, Deck(), TunnelerWeak.EncounterIdEntry, 8, 70, 70);
            Assert.Equal(23, Tunneler.FromBelowDamage(a8.State));
        }
    }

    public static void Test_Act2Fidelity_CardAmountsByRulesVersion()
    {
        // PHANTOM_BLADES: v0.113.0 Models.Cards/PhantomBlades.cs:118 PowerVar 8, v0.111.0 9 (P2UZ19X1GGNQ floor 9 recorded 9).
        // SPEEDSTER: v0.113.0 3, v0.111.0 2 (EC039PTFQWV5 floor 15 recorded 2).
        Assert.Equal(8m, new PhantomBlades().CreateVars()[PhantomBlades.PhantomBladesPowerKey].BaseValue);
        Assert.Equal(3m, new Speedster().CreateVars()[Speedster.PowerVarName].BaseValue);
        // DOWSING is gated by the frozen copy DowsingV0111 (env/v0113-gates pattern), selected through the registry.
        Assert.Equal(4m, new CardInstance(CardRegistry.Get(Dowsing.CardId), 1).Vars[Dowsing.RoomsKey].BaseValue);
        using (GameVersions.Use(GameVersions.V0111))
        {
            Assert.Equal(9m, new PhantomBlades().CreateVars()[PhantomBlades.PhantomBladesPowerKey].BaseValue);
            Assert.Equal(2m, new Speedster().CreateVars()[Speedster.PowerVarName].BaseValue);
            // v0.111.0 Models.Cards/Dowsing.cs:59,96: the quest completes after 5 Unknown rooms (GM28D28DX794 floor 8).
            var old = new CardInstance(CardRegistry.Get(Dowsing.CardId), 1);
            Assert.True(old.Def is DowsingV0111, "the frozen v0.111.0 copy");
            Assert.Equal(5m, old.Vars[Dowsing.RoomsKey].BaseValue);
        }
    }

    // ---- G3 harness: recorder gaps that stopped the old recordings before Act 2 ------------------------------------

    public static void Test_Act2Fidelity_ShopRemoveSnapshotAfterPaymentIsRecognised()
    {
        // NBNDT3S61AUM floor 30, DSB363J2LQWZ floor 23, P2UZ19X1GGNQ / G0G2JMFEYHRS floor 6: the shop_remove pre_state
        // (hook MerchantCardRemovalEntry.OnTryPurchaseWrapper, committed) already has the price paid and the slot used.
        var oracle = JsonNode.Parse("""{"shop":{"entries":[{"category":"card","stocked":true},{"category":"card_removal","stocked":false}]}}""")!.AsObject();
        var gold = new FieldDiff("player.gold", JsonValue.Create(395), JsonValue.Create(470), DiffSeverity.Hard);
        var slot = new FieldDiff("shop.entries[1].stocked", JsonValue.Create(false), JsonValue.Create(true), DiffSeverity.Hard);
        Assert.True(G3Loop.IsPostPurchaseRemovalSnapshot(new[] { gold, slot }, oracle, 75));
        Assert.False(G3Loop.IsPostPurchaseRemovalSnapshot(new[] { gold, slot }, oracle, 50), "the gold gap must be the price");
        var cardSlot = new FieldDiff("shop.entries[0].stocked", JsonValue.Create(false), JsonValue.Create(true), DiffSeverity.Hard);
        Assert.False(G3Loop.IsPostPurchaseRemovalSnapshot(new[] { gold, cardSlot }, oracle, 75), "only the removal slot may differ");
        Assert.False(G3Loop.IsPostPurchaseRemovalSnapshot(new[] { slot }, oracle, 75), "the gold must differ");
        var hp = new FieldDiff("player.hp", JsonValue.Create(10), JsonValue.Create(12), DiffSeverity.Hard);
        Assert.False(G3Loop.IsPostPurchaseRemovalSnapshot(new[] { gold, hp }, oracle, 75));
    }

    public static void Test_Act2Fidelity_CancelledSmithSelectIsANoOp()
    {
        // EC039PTFQWV5 / PLRUV49CRFQW floor 12: SMITH opened and backed out of (Cancelable prefs,
        // Entities.RestSite/SmithRestSiteOption.cs:259-266), then HEAL.
        var cancelled = JsonNode.Parse("""{"action":{"type":"choose","context":"rest","kind":"cards","choice_type":"DeckCard","picks":[],"skipped":true}}""")!.AsObject();
        Assert.True(G3Replay.IsCancelledRestSelect(cancelled));
        var smith = JsonNode.Parse("""{"action":{"type":"choose","context":"rest","kind":"cards","picks":[{"index":null,"card_id":"ADRENALINE"}],"skipped":false}}""")!.AsObject();
        Assert.False(G3Replay.IsCancelledRestSelect(smith));
        var shop = JsonNode.Parse("""{"action":{"type":"choose","context":"shop","kind":"cards","picks":[],"skipped":true}}""")!.AsObject();
        Assert.False(G3Replay.IsCancelledRestSelect(shop));
    }

    public static void Test_Act2Fidelity_EventReloadedAfterTheChoiceKeepsTheChoice()
    {
        // PLRUV49CRFQW floor 18 OROBAS: attempt 1 picks GLASS_EYE, the reloaded attempt 2 opens on the proceed.
        var segments = JsonNode.Parse("""
            [{"id":"s56","kind":"room","act":2,"floor":18,"room_type":"Event","room_model_id":"EVENT.OROBAS","attempt":1,
              "decisions":[{"action":{"type":"event_option","text_key":"GLASS_EYE"}},{"action":{"type":"event_proceed","text_key":"PROCEED"}}]},
             {"id":"s57","kind":"room","act":2,"floor":18,"room_type":"Event","room_model_id":"EVENT.OROBAS","attempt":2,
              "decisions":[{"action":{"type":"event_proceed","text_key":"PROCEED"}}]}]
            """)!.AsArray();
        Assert.True(G3Replay.ResumedAfterChoice(segments, segments[0]!.AsObject(), 2));
        var retried = JsonNode.Parse("""
            [{"id":"s1","kind":"room","act":1,"floor":3,"room_type":"Event","room_model_id":"EVENT.X","attempt":1,
              "decisions":[{"action":{"type":"event_option","text_key":"A"}}]},
             {"id":"s2","kind":"room","act":1,"floor":3,"room_type":"Event","room_model_id":"EVENT.X","attempt":2,
              "decisions":[{"action":{"type":"event_option","text_key":"B"}}]}]
            """)!.AsArray();
        Assert.False(G3Replay.ResumedAfterChoice(retried, retried[0]!.AsObject(), 2), "a reload that replays the options is a retry");
    }
}

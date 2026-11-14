using System.Text;
using System.Text.Json;
using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Random;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Relics;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

/// <summary>
/// The Fool observation append (v0.113.0, 2026-11-14): arrows, enemy_arrows, hand_calc and the card_tags table, on a
/// hand-built combat with arrows and melodies; zeros for other characters; the pre-existing buffers are byte-identical
/// for non-Fool play.
/// </summary>
public static partial class VecEncoderTests
{
    /// <summary>The 43 buffers that existed before the Fool append (schema order, buffers 0-42).</summary>
    private static readonly string[] PreFoolBuffers =
    {
        "global_i", "global_f", "hand", "hand_f", "hand_dmg", "deck", "draw_counts", "discard_counts", "exhaust_counts",
        "relics", "potions", "powers_player", "orbs", "enemies", "enemy_intents", "enemy_powers", "allies", "ally_powers",
        "map_nodes", "rewards", "card_reward", "card_reward_alts", "shop", "rest", "event_options", "prompt_options",
        "cand", "cand_n", "reward", "terminated", "truncated", "status", "episode", "aux", "last_episode",
        "global_x", "hand_x", "draw_marked", "discard_order", "exhaust_order", "event_option_values", "reward_choices",
        "map_routes",
    };

    /// <summary>
    /// Digest of <see cref="PreFoolBuffers"/> (their specs, then the observation bytes of every third decision point of
    /// 10 seeded random runs of the five non-Fool characters) on v0.113.0 rules with the Fool locked.
    /// History: 9b554f1ffd9002e2 was measured on fool/base 674ab7b before the Fool append and held through fool/int. The
    /// v0.113.0 treasure-room fix (fool/replay e617f25: TreasureRoom.TakeRelic draws the AwardRelics StableShuffle on the
    /// treasure RNG) changes these random runs, so the digest moved to 05a0d816f47c8db7. Control (integ/v0113-fool after
    /// the fool/replay merge, 2026-11-14): with only that one treasure draw disabled the test gives exactly 9b554f1ffd9002e2
    /// again (2306 states, 1909 in combat; fixed rules: 2303 states, 1902 in combat), so the rule fix is the only cause. Re-pinned once, for that reason only. The rule-independent proof that the
    /// Fool observation work left the 43 buffers alone is <see cref="PreFoolDigestV0111"/>.
    /// </summary>
    private const string PreFoolDigest = "05a0d816f47c8db7";

    /// <summary>
    /// The same digest on v0.111.0 rules (no v0.113.0 rule fix can move it). Measured on fool/base 674ab7b (before the Fool
    /// encoder work, with this digest code added temporarily) and on integ/v0113-fool after the fool/replay merge: both
    /// e68a916d3f206d7a (2211 states, 1817 in combat). The same temporary code on fool/base under v0.113.0 rules gave
    /// 9b554f1ffd9002e2 (2306 states), the original v0.113.0 pin.
    /// </summary>
    private const string PreFoolDigestV0111 = "e68a916d3f206d7a";

    public static void Test_VecFool_PreExistingBuffersUnchangedForNonFoolPlay()
    {
        // fool/int: the v0.113.0 default profile has the Fool unlocked; the digest is measured with the Fool locked
        // (STS2_FOOL_LOCKED / UseFoolLocked): it proves the 43 old buffers are byte-identical for non-Fool play.
        using var foolLocked = UnlockProfile.UseFoolLocked();
        using var rules = GameVersions.Use(GameVersions.V0113);
        Assert.Equal(PreFoolDigest, PreFoolBuffersDigest(), "the 43 pre-existing buffers must stay byte-identical for non-Fool play");
    }

    public static void Test_VecFool_PreExistingBuffersUnchangedForNonFoolPlay_V0111()
    {
        using var rules = GameVersions.Use(GameVersions.V0111);
        Assert.Equal(PreFoolDigestV0111, PreFoolBuffersDigest(), "the 43 pre-existing buffers must stay byte-identical for non-Fool play (v0.111.0 rules)");
    }

    private static string PreFoolBuffersDigest()
    {
        var digests = new List<ulong>();
        var spec = new StringBuilder();
        for (int k = 0; k < PreFoolBuffers.Length; k++)
        {
            var b = Schema.Buffers[k];
            Assert.Equal(PreFoolBuffers[k], b.Name, $"buffer {k} keeps its index");
            spec.Append(b.Name).Append('|').Append(b.DType).Append('|').Append(string.Join(",", b.Shape)).Append('|')
                .Append(b.Fields == null ? "-" : string.Join(",", b.Fields)).Append('\n');
        }
        digests.Add(DeterministicHash.XxHash64(Encoding.UTF8.GetBytes(spec.ToString())));
        using var nb = new NativeBuffers(1);
        int visits = 0;
        int states = 0;
        int combat = 0;
        int nonZeroFool = 0;
        Playouts(10, 700, 113, heal: true, sim =>
        {
            if (visits++ % 3 != 0)
            {
                return true;
            }
            EncodeInto(sim, nb, out var st);
            states++;
            foreach (int v in nb.All<int>(Buf.Arrows))
            {
                nonZeroFool += v != 0 ? 1 : 0;
            }
            foreach (int v in nb.All<int>(Buf.EnemyArrows))
            {
                nonZeroFool += v != 0 ? 1 : 0;
            }
            combat += sim.State.Combat is { IsInProgress: true } ? 1 : 0;
            ulong h = (ulong)(int)st;
            for (int k = 0; k < PreFoolBuffers.Length; k++)
            {
                if (Buf.Observation.Contains(k))
                {
                    h = h * 31 + DeterministicHash.XxHash64(nb.AllBytes(k));
                }
            }
            digests.Add(h);
            return true;
        });
        var bytes = new byte[digests.Count * 8];
        for (int i = 0; i < digests.Count; i++)
        {
            BitConverter.TryWriteBytes(bytes.AsSpan(i * 8), digests[i]);
        }
        string digest = DeterministicHash.XxHash64(bytes).ToString("x16");
        Console.WriteLine($"     pre-Fool buffers ({GameVersions.Current}): {states} states ({combat} combat), digest {digest}");
        Assert.True(states > 1500 && combat > 500, $"{states} states, {combat} in combat");
        Assert.Equal(0, nonZeroFool, "arrows / enemy_arrows are zero for characters without arrows or melodies");
        return digest;
    }

    // ---- the Fool fields on a hand-built combat -------------------------------------------------------------------

    /// <summary>The first combat decision point of an Ironclad run (v0.113.0 rules), every enemy at 999 HP.</summary>
    private static RunSim FoolFieldsCombat(string seed)
    {
        var sim = RunSim.NewRun(new RunConfig(seed, "IRONCLAD", 0) { Content = ContentFilter.PortedOnly });
        for (int step = 0; step < 500 && !sim.IsTerminal; step++)
        {
            if (sim.Phase == RunPhase.Combat && !sim.HasPendingChoice && sim.State.Combat is { IsInProgress: true })
            {
                foreach (var m in sim.State.Combat.Monsters)
                {
                    m.MaxHp = 999;
                    m.CurrentHp = 999;
                }
                return sim;
            }
            sim.Step(sim.LegalActions()[0]);
        }
        Assert.Fail("no combat decision point reached");
        return sim;
    }

    private static CardInstance ToHand(CombatState cs, string cardId)
    {
        var card = cs.CreateCard(cardId, cs.Player);
        cs.Player.Hand.AddInternal(card);
        return card;
    }

    private static int[] Row(Span<int> table, int width, int row) => table.Slice(row * width, width).ToArray();

    private static int HandRowOf(CombatState cs, CardInstance card)
    {
        int i = cs.Player.Hand.Cards.ToList().IndexOf(card);
        Assert.True(i >= 0 && i < Caps.Hand, $"{card.Id} is in the encoded hand rows");
        return i;
    }

    /// <summary>
    /// arrows and enemy_arrows on an Ironclad combat given three arrow slots: zero before any slot; slot counts by status
    /// after FOOLISH_SHOT impales the last enemy; the melody symbols after WAH_BLAST (Wah) and KI_REST (Ki); the
    /// IMPALED_POWER HitCounter after a powered hit by the player (WAH_BLAST hits the impaled enemy); a Destroyed arrow;
    /// only the impaled enemy's row is set, at its <c>enemies</c> row.
    /// </summary>
    public static void Test_VecFool_ArrowsMelodiesAndImpaledEnemies()
    {
        var sim = FoolFieldsCombat("VEC-FOOL-ARROWS");
        var cs = sim.State.Combat!;
        var cp = cs.Player;
        using var nb = new NativeBuffers(1);
        var s = nb.Slot(0);
        int ew = Schema.EnemyArrowFields.Length;

        EncodeInto(sim, nb, out _);
        Assert.SequenceEqual(new int[Schema.ArrowFields.Length], s.Arrows.ToArray(), "no slot, no melody: arrows all zero");
        Assert.SequenceEqual(new int[Caps.Enemies * ew], s.EnemyArrows.ToArray(), "no slot: enemy_arrows all zero");

        for (int i = 0; i < 3; i++)
        {
            ArrowCmd.GainArrowSlot(cp);
        }
        EncodeInto(sim, nb, out _);
        Assert.SequenceEqual(new[] { 3, 3, 0, 0, 0, 0, 0, 0, 0, 0 }, s.Arrows.ToArray(), "three ready slots");

        int j = cs.Monsters.Count - 1;
        var target = cs.Monsters[j];
        Assert.True(target.IsEnemy && target.IsAlive && j < Caps.Enemies);
        CardCmd.AutoPlay(cs, ToHand(cs, FoolishShot.CardId), target);
        var impaled = ArrowCmd.GetImpaledPowerOf(target, cp);
        Assert.NotNull(impaled);
        Assert.Equal(ArrowStatus.Away, cp.Arrows[2].Status, "the last ready slot was shot (ArrowCmd A2)");
        EncodeInto(sim, nb, out _);
        Assert.SequenceEqual(new[] { 3, 2, 1, 0, 0, 0, 0, 0, 0, 0 }, s.Arrows.ToArray(), "one arrow away; FOOLISH_SHOT has no melody tag");
        for (int r = 0; r < Caps.Enemies; r++)
        {
            Assert.SequenceEqual(r == j ? new[] { 1, ImpaledPower.HitCounterStart } : new int[ew], Row(s.EnemyArrows, ew, r),
                $"enemy_arrows row {r} (the impaling hit does not count)");
        }

        CardCmd.AutoPlay(cs, ToHand(cs, WahBlast.CardId), null);
        Assert.Equal(ImpaledPower.HitCounterStart - 1, impaled!.HitCounter, "WAH_BLAST is a powered hit by the applier");
        EncodeInto(sim, nb, out _);
        Assert.SequenceEqual(new[] { 3, 2, 1, 0, 1, 0, 0, 1, 0, 0 }, s.Arrows.ToArray(), "Wah lit");
        Assert.SequenceEqual(new[] { 1, ImpaledPower.HitCounterStart - 1 }, Row(s.EnemyArrows, ew, j), "the icon's number = HitCounter");
        Assert.Equal(impaled.HitCounter, PlayerView.DisplayAmountToPlayer(cs, impaled), "same number as enemy_powers");

        CardCmd.AutoPlay(cs, ToHand(cs, KiRest.CardId), null);
        cp.Arrows[0].Status = ArrowStatus.Destroyed;
        EncodeInto(sim, nb, out var st);
        Assert.SequenceEqual(new[] { 3, 1, 1, 1, 1, 0, 1, 2, 0, 0 }, s.Arrows.ToArray(), "Wah and Ki lit; one ready, one away, one destroyed");
        Assert.Equal(MelodyCmd.MelodiesThisTurn(cs, cp), s.Arrows[ArrowCol.MelodyN]);

        // purity and H1 with arrows on an enemy: encoding keeps the hash; a reshuffled draw pile gives the same bytes
        ulong before = sim.StateHash();
        using var nb2 = new NativeBuffers(1);
        EncodeInto(sim, nb2, out _);
        Assert.Equal(before, sim.StateHash(), "encoding changes no state");
        Assert.Null(FirstDifference(nb, nb2), "encoding twice gives the same bytes");
        var clone = sim.Clone();
        var draw = clone.State.Combat!.Player.DrawPile.MutableCards;
        Assert.True(draw.Count >= 2, "draw pile to reshuffle");
        draw.Reverse();
        Assert.NotEqual(before, clone.StateHash());
        EncodeInto(clone, nb2, out var st2);
        Assert.Equal(st, st2);
        Assert.Null(FirstDifference(nb, nb2), "a reshuffled draw pile encodes to the same bytes");
    }

    /// <summary>
    /// hand_calc: the hooked hit count (MELODIC_SHOT: 1 + melodies, + 1 with THUMBSCREW; SWORD_BOOMERANG: the game's
    /// HitCountVar in the sim's Repeat var, + 1 with THUMBSCREW) next to the unchanged <c>hits</c> column; the first plain
    /// CalculatedVar (COMPILE_DRIVER's CalculatedCards); and AIM in the existing hand_dmg (the card text folds Aim into its
    /// damage number, so no separate column).
    /// </summary>
    public static void Test_VecFool_HandCalcHitsCalculatedVarAndAimInDamage()
    {
        var sim = FoolFieldsCombat("VEC-FOOL-HANDCALC");
        var cs = sim.State.Combat!;
        var cp = cs.Player;
        ArrowCmd.GainArrowSlot(cp);
        CardCmd.AutoPlay(cs, ToHand(cs, WahBlast.CardId), null);
        CardCmd.AutoPlay(cs, ToHand(cs, KiRest.CardId), null);
        while (cp.Hand.Count > 5)
        {
            cp.Hand.MutableCards.RemoveAt(cp.Hand.Count - 1);
        }
        var melodic = ToHand(cs, MelodicShot.CardId);
        var boomerang = ToHand(cs, SwordBoomerang.CardId);
        var driver = ToHand(cs, CompileDriver.CardId);
        var foolish = ToHand(cs, FoolishShot.CardId);
        using var nb = new NativeBuffers(1);
        var s = nb.Slot(0);
        int w = Schema.HandCalcFields.Length;
        int hc = Schema.HC;

        EncodeInto(sim, nb, out _);
        var mRow = Row(s.HandCalc, w, HandRowOf(cs, melodic));
        Assert.Equal(3, mRow[HcCol.HitsPreview], "MELODIC_SHOT: 1 + 2 melodies");
        Assert.Equal((int)CardPreview.Hits(cs, melodic, null)!.Value, mRow[HcCol.HitsPreview]);
        Assert.Equal(0, mRow[HcCol.CalcVarId], "its CalculatedHits is a CalculatedHitCountVar (hits_preview), not a plain CalculatedVar");
        Assert.Equal(PlayerView.HitCount(melodic) ?? 0, s.Hand[HandRowOf(cs, melodic) * hc + HC.Hits], "the hand hits column keeps its meaning");
        var bRow = Row(s.HandCalc, w, HandRowOf(cs, boomerang));
        Assert.Equal(boomerang.Vars[DynamicVarSet.RepeatName].IntValue, bRow[HcCol.HitsPreview], "SWORD_BOOMERANG without hooks");
        var dRow = Row(s.HandCalc, w, HandRowOf(cs, driver));
        Assert.Equal(Vocab.CardVar("CalculatedCards"), dRow[HcCol.CalcVarId], "COMPILE_DRIVER's CalculatedCards");
        Assert.True(dRow[HcCol.CalcVarId] > VocabList.Unknown, "a known card_vars id");
        Assert.Equal((int)((CalculatedVar)driver.Vars["CalculatedCards"]).Calculate(cs, driver, null), dRow[HcCol.CalcValue]);
        Assert.Equal(1, dRow[HcCol.HitsPreview], "a one-hit attack");

        RelicCmd.Obtain(cs.Run, new Thumbscrew(), cp);
        EncodeInto(sim, nb, out _);
        Assert.Equal(4, Row(s.HandCalc, w, HandRowOf(cs, melodic))[HcCol.HitsPreview], "THUMBSCREW: +1 hit on a multi-hit attack");
        Assert.Equal(boomerang.Vars[DynamicVarSet.RepeatName].IntValue + 1, Row(s.HandCalc, w, HandRowOf(cs, boomerang))[HcCol.HitsPreview],
            "v0.113.0: SWORD_BOOMERANG's hit count is a HitCountVar, hooked");
        Assert.Equal(PlayerView.HitCount(melodic) ?? 0, s.Hand[HandRowOf(cs, melodic) * hc + HC.Hits], "hits stays unhooked");

        // AIM: the card's damage number already includes it (AimPower.ModifyDamageAdditive on FromArrow damage)
        int j = 0;
        while (!(cs.Monsters[j].IsEnemy && cs.Monsters[j].IsAlive))
        {
            j++;
        }
        int fi = HandRowOf(cs, foolish);
        int di = HandRowOf(cs, driver);
        float plain = s.HandDmg[fi * Caps.Enemies + j];
        float driverPlain = s.HandDmg[di * Caps.Enemies + j];
        Assert.True(plain >= 15, $"FOOLISH_SHOT shows its damage ({plain})");
        PowerCmd.Apply<AimPower>(cs, cp, 4m, cp, null);
        EncodeInto(sim, nb, out _);
        Assert.Equal(plain + 4, s.HandDmg[fi * Caps.Enemies + j], "Aim 4 adds 4 to the shown arrow damage");
        Assert.Equal(driverPlain, s.HandDmg[di * Caps.Enemies + j], "Aim does not touch a non-arrow attack");
    }

    /// <summary>
    /// The card_tags table: one tag_mask per cards vocab id (bit = 1 &lt;&lt; CardTag, the game's enum order, published as
    /// enum CardTag); ported defs carry their CanonicalTags, unported ids and rows 0 / 1 are zero.
    /// </summary>
    public static void Test_VecFool_CardTagsTable()
    {
        Assert.SequenceEqual(new[] { "None", "Strike", "Defend", "Minion", "OstyAttack", "Shiv", "Wah", "Cho", "Ki", "Shoot" },
            Vocab.Enums.Single(e => e.Name == "CardTag").Values.ToArray(), "Entities.Cards/CardTag.cs order");
        var rows = CardTags.Rows;
        Assert.Equal(Vocab.Cards.Count, rows.Count);
        Assert.Equal(0, rows[0][0]);
        Assert.Equal(0, rows[1][0]);
        int Mask(string id) => rows[Vocab.Card(id)][0];
        Assert.Equal(1 << (int)CardTag.Shoot, Mask(FoolishShot.CardId));
        Assert.Equal(1 << (int)CardTag.Shoot, Mask(MelodicShot.CardId));
        Assert.Equal(1 << (int)CardTag.Wah, Mask(WahBlast.CardId));
        Assert.Equal(1 << (int)CardTag.Ki, Mask(KiRest.CardId));
        Assert.Equal(1 << (int)CardTag.Strike, Mask(StrikeIronclad.CardId));
        Assert.Equal(1 << (int)CardTag.Defend, Mask(DefendSilent.CardId));
        Assert.Equal(0, Mask(CompileDriver.CardId));
        int ported = 0;
        int tagged = 0;
        var names = Vocab.Cards.Names;
        for (int i = 2; i < names.Count; i++)
        {
            bool isPorted = CardStatic.Rows[i][CardStatic.Col("ported")] == 1;
            if (isPorted)
            {
                ported++;
                int want = CardTags.MaskOf(CardRegistry.Get(names[i]));
                Assert.Equal(want, rows[i][0], names[i]);
                tagged += want != 0 ? 1 : 0;
            }
            else
            {
                Assert.Equal(0, rows[i][0], $"{names[i]} is not ported: tags unknown, row zero");
            }
            Assert.Equal(0, rows[i][0] & 1, $"{names[i]}: bit 0 (None) is never set");
        }
        Assert.True(ported > 500 && tagged > 20, $"{ported} ported, {tagged} tagged");
        using var doc = JsonDocument.Parse(Schema.ToJson());
        var ct = doc.RootElement.GetProperty("card_tags");
        Assert.SequenceEqual(new[] { "tag_mask" }, ct.GetProperty("fields").EnumerateArray().Select(e => e.GetString()!).ToArray());
        Assert.Equal(Vocab.Cards.Count, ct.GetProperty("rows").GetArrayLength());
        Assert.Equal(1 << (int)CardTag.Shoot, ct.GetProperty("rows")[Vocab.Card(FoolishShot.CardId)][0].GetInt32());
    }
}

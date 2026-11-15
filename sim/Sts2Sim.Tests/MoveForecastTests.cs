using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Combat.Pipeline;
using Sts2Sim.Core.Monsters;
using Sts2Sim.Core.Powers;
using Sts2Sim.Core.Registry;
using Sts2Sim.Core.Run;
using Sts2Sim.Core.State;
using Sts2Sim.Core.Unlocks;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

/// <summary>
/// The enemy move forecast walker (inputs v3, 2026-11-15; Sts2Sim.Core/Monsters/MoveForecast.cs; SPEC night/v3 section 2
/// and 7.1): the Act-2 bosses at every point of their patterns, the cases written as unknown (random branch, a conditional
/// branch not on the whitelist, a computed-damage step), correctness of known steps under reseeded clones, and that the
/// forecast is a function of what the player can see.
/// </summary>
public static class MoveForecastTests
{
    private const int A10 = 10;
    private const int BigHp = 5000;

    private static IReadOnlyList<string> Deck()
    {
        var deck = new List<string>();
        for (int i = 0; i < 5; i++)
        {
            deck.Add(StrikeIronclad.CardId);
            deck.Add(DefendIronclad.CardId);
        }
        return deck;
    }

    private static CombatSim Start(string encounterId, ulong seed = 7)
        => CombatSim.Create(seed, Deck(), encounterId, A10, BigHp, BigHp);

    /// <summary>To the next player decision with EndTurn legal; prompts answered with the first option.</summary>
    private static void ToDecision(CombatSim sim)
    {
        var legal = new List<GameAction>(32);
        for (int guard = 0; guard < 50 && !sim.IsTerminal; guard++)
        {
            sim.LegalActions(legal);
            if (legal.Contains(GameAction.EndTurn))
            {
                return;
            }
            sim.Step(legal[0]);
        }
    }

    private static void EndTurn(CombatSim sim)
    {
        sim.Step(GameAction.EndTurn);
        ToDecision(sim);
    }

    private static MonsterState Monster(CombatSim sim, string id) => sim.State.Monsters.First(m => m.MonsterId == id);

    private static MoveForecastResult Forecast(CombatState cs, MonsterState m)
    {
        Assert.True(MoveForecast.Compute(cs, m, out var r), $"{m.MonsterId}: forecast computed");
        return r;
    }

    private static (int Type, int Damage, int Times, int CardCount)[] Views(CombatState cs, MonsterState m, IReadOnlyList<AbstractIntent>? intents)
    {
        Assert.NotNull(intents, "intents of a known step");
        var targets = new CreatureState[] { cs.Player };
        return intents!.Select(i => PlayerView.Intent(cs, m, i, targets)).Select(v => ((int)v.Type, v.Damage ?? 0, v.Times ?? 0, v.CardCount ?? 0)).ToArray();
    }

    private static void AssertStep(MoveForecastResult r, string? move1, string? move2, int cycle, string what)
    {
        Assert.Equal(move1 != null, r.Known1, $"{what}: known_1");
        Assert.Equal(move2 != null, r.Known2, $"{what}: known_2");
        Assert.Equal(move1, r.Move1?.Id, $"{what}: step 1");
        Assert.Equal(move2, r.Move2?.Id, $"{what}: step 2");
        Assert.Equal(move1 != null, r.Intents1 != null, $"{what}: step 1 intents present iff known");
        Assert.Equal(move2 != null, r.Intents2 != null, $"{what}: step 2 intents present iff known");
        Assert.Equal(cycle, r.CycleLen, $"{what}: cycle_len");
    }

    // ---- Act-2 bosses -------------------------------------------------------------------------------------------

    public static void Test_V3Forecast_KnowledgeDemonCycle()
    {
        const string Curse = KnowledgeDemon.CurseOfKnowledgeMoveId, Slap = KnowledgeDemon.SlapMoveId,
            Ko = KnowledgeDemon.KnowledgeOverwhelmingMoveId, Ponder = KnowledgeDemon.PonderMoveId;
        // (shown, step 1, step 2, cycle_len) turn by turn; the counter (curse choices shown) is 0, 1, 2 in the first three
        // cycles and 3 from turn 9 on, when the branch after PONDER goes to SLAP and the cycle shortens to 3
        var expected = new (string Shown, string S1, string S2, int Cycle)[]
        {
            (Curse, Slap, Ko, 0), (Slap, Ko, Ponder, 4), (Ko, Ponder, Curse, 4), (Ponder, Curse, Slap, 4),
            (Curse, Slap, Ko, 0), (Slap, Ko, Ponder, 4), (Ko, Ponder, Curse, 4), (Ponder, Curse, Slap, 4),
            (Curse, Slap, Ko, 0), (Slap, Ko, Ponder, 3), (Ko, Ponder, Slap, 3), (Ponder, Slap, Ko, 3),
            (Slap, Ko, Ponder, 3), (Ko, Ponder, Slap, 3),
        };
        var sim = Start(KnowledgeDemonBoss.EncounterIdEntry);
        ToDecision(sim);
        for (int t = 0; t < expected.Length; t++)
        {
            Assert.False(sim.IsTerminal, $"turn {t}: combat still running");
            var cs = sim.State; // the curse prompt resumes on a cloned state: re-read every turn
            var kd = Monster(sim, KnowledgeDemon.MonsterIdEntry);
            var (shown, s1, s2, cycle) = expected[t];
            Assert.Equal(shown, kd.Ai.NextMove!.Id, $"turn {t}: shown move");
            var r = Forecast(cs, kd);
            AssertStep(r, s1, s2, cycle, $"turn {t} ({shown})");
            Assert.Equal(t, r.MovesDone, $"turn {t}: moves_done");
            int str = kd.GetPower<StrengthPower>()?.Amount ?? 0;
            Assert.Equal(3 * (t / 4), str, $"turn {t}: Strength from the Ponders performed so far");
            foreach (var (move, intents) in new[] { (s1, r.Intents1), (s2, r.Intents2) })
            {
                var v = Views(cs, kd, intents);
                switch (move)
                {
                    case Slap:
                        Assert.SequenceEqual(new[] { ((int)IntentType.Attack, 18 + str, 1, 0) }, v, $"turn {t}: SLAP view");
                        break;
                    case Ko:
                        Assert.SequenceEqual(new[] { ((int)IntentType.Attack, 9 + str, 3, 0) }, v, $"turn {t}: KO view");
                        break;
                    case Ponder:
                        Assert.SequenceEqual(new[] { ((int)IntentType.Attack, 13 + str, 1, 0), ((int)IntentType.Heal, 0, 0, 0), ((int)IntentType.Buff, 0, 0, 0) }, v, $"turn {t}: PONDER view");
                        break;
                    case Curse:
                        Assert.SequenceEqual(new[] { ((int)IntentType.Debuff, 0, 0, 0) }, v, $"turn {t}: CURSE view");
                        break;
                }
            }
            EndTurn(sim);
        }
    }

    public static void Test_V3Forecast_InsatiableThrashVsThrash2()
    {
        const string Liquify = TheInsatiable.LiquifyGroundMoveId, Thrash = TheInsatiable.ThrashMoveId, Thrash2 = TheInsatiable.Thrash2MoveId,
            Bite = TheInsatiable.LungingBiteMoveId, Salivate = TheInsatiable.SalivateMoveId;
        var expected = new (string Shown, string S1, string S2, int Cycle)[]
        {
            (Liquify, Thrash, Bite, 0), (Thrash, Bite, Salivate, 4), (Bite, Salivate, Thrash2, 4), (Salivate, Thrash2, Thrash, 4),
            (Thrash2, Thrash, Bite, 4), (Thrash, Bite, Salivate, 4),
        };
        var sim = Start(TheInsatiableBoss.EncounterIdEntry);
        ToDecision(sim);
        int t = 0;
        bool sawThrash = false, sawThrash2 = false;
        for (; t < expected.Length && !sim.IsTerminal; t++)
        {
            var ins = Monster(sim, TheInsatiable.MonsterIdEntry);
            var (shown, s1, s2, cycle) = expected[t];
            Assert.Equal(shown, ins.Ai.NextMove!.Id, $"turn {t}: shown move");
            AssertStep(Forecast(sim.State, ins), s1, s2, cycle, $"turn {t} ({shown})");
            sawThrash |= shown == Thrash;
            sawThrash2 |= shown == Thrash2;
            // keep the Sandpit from ending the combat: play Frantic Escape whenever it is in hand
            PlayAll(sim, FranticEscape.CardId);
            EndTurn(sim);
        }
        Assert.True(sawThrash && sawThrash2, $"THRASH and THRASH_2 both checked (reached turn {t})");
        // THRASH and THRASH_2 show the same intents; the last performed move tells them apart
        var ins2 = Monster(sim, TheInsatiable.MonsterIdEntry);
        var th = (MoveStateDef)ins2.Ai.Machine.Get(Thrash);
        var th2 = (MoveStateDef)ins2.Ai.Machine.Get(Thrash2);
        Assert.Equal(th.Intents.Count, th2.Intents.Count);
        Assert.Equal(th.Intents[0].IntentType, th2.Intents[0].IntentType);
    }

    private static void PlayAll(CombatSim sim, string cardId)
    {
        for (int guard = 0; guard < 10 && !sim.IsTerminal; guard++)
        {
            var legal = sim.LegalActions();
            int found = -1;
            for (int i = 0; i < legal.Count; i++)
            {
                int h = legal[i].CardIndex;
                if (legal[i].Kind == ActionKind.PlayCard && h >= 0 && h < sim.State.Player.Hand.Count
                    && sim.State.Player.Hand.Cards[h].Def.Id == cardId)
                {
                    found = i;
                    break;
                }
            }
            if (found < 0)
            {
                return;
            }
            sim.Step(legal[found]);
            ToDecision(sim);
        }
    }

    public static void Test_V3Forecast_KaiserCrabArms()
    {
        var crusherOrder = new[] { Crusher.ThrashMoveId, Crusher.EnlargingStrikeMoveId, Crusher.BugStingMoveId, Crusher.AdaptMoveId, Crusher.GuardedStrikeMoveId };
        var rocketOrder = new[] { Rocket.CalculatingMoveId, Rocket.PreciseSmashMoveId, Rocket.ChargeUpMoveId, Rocket.RocketClawMoveId, Rocket.RechargeMoveId };
        var sim = Start(KaiserCrabBoss.EncounterIdEntry);
        ToDecision(sim);
        int checkedArms = 0;
        for (int t = 0; t < 7 && !sim.IsTerminal; t++)
        {
            foreach (var (id, order) in new[] { (Crusher.MonsterIdEntry, crusherOrder), (Rocket.MonsterIdEntry, rocketOrder) })
            {
                var arm = Monster(sim, id);
                int i = Array.IndexOf(order, arm.Ai.NextMove!.Id);
                Assert.True(i >= 0, $"{id} turn {t}: shown {arm.Ai.NextMove!.Id} is in the def order");
                Assert.Equal(t % 5, i, $"{id} turn {t}: cycle position");
                AssertStep(Forecast(sim.State, arm), order[(i + 1) % 5], order[(i + 2) % 5], 5, $"{id} turn {t}");
                checkedArms++;
            }
            EndTurn(sim);
        }
        Assert.Equal(14, checkedArms, "7 turns x 2 arms");
    }

    // ---- unknown cases ------------------------------------------------------------------------------------------

    public static void Test_V3Forecast_RandomBranchIsUnknown()
    {
        var sim = Start(TwoTailedRatsNormal.EncounterIdEntry);
        ToDecision(sim);
        int rats = 0;
        for (int t = 0; t < 5 && !sim.IsTerminal; t++)
        {
            foreach (var m in sim.State.Monsters.Where(m => m.MonsterId == TwoTailedRat.MonsterIdEntry && m.IsAlive))
            {
                var next = m.Ai.NextMove!;
                Assert.True(next.FollowUpState is RandomBranchStateDef, "every rat move is followed by the random branch");
                var r = Forecast(sim.State, m);
                AssertStep(r, null, null, 0, $"rat {m.CombatId} turn {t}");
                Assert.True(r.MovesDone <= t, $"rat {m.CombatId} turn {t}: moves_done {r.MovesDone}");
                rats++;
            }
            EndTurn(sim);
        }
        Assert.True(rats >= 5, $"{rats} rat forecasts checked");
    }

    public static void Test_V3Forecast_NotWhitelistedConditionalIsUnknown()
    {
        // FROG_KNIGHT: TONGUE_LASH -> STRIKE_DOWN_EVIL -> FOR_THE_QUEEN -> HalfHealth branch (HP threshold + extra flag, not whitelisted)
        Assert.Null(ForecastWhitelist.Find(FrogKnight.MonsterIdEntry, FrogKnight.HalfHealthStateId), "the Frog Knight branch is not whitelisted");
        var sim = Start(FrogKnightNormal.EncounterIdEntry);
        ToDecision(sim);
        var expected = new (string Shown, string? S1, string? S2)[]
        {
            (FrogKnight.TongueLashMoveId, FrogKnight.StrikeDownEvilMoveId, FrogKnight.ForTheQueenMoveId),
            (FrogKnight.StrikeDownEvilMoveId, FrogKnight.ForTheQueenMoveId, null),
            (FrogKnight.ForTheQueenMoveId, null, null),
        };
        for (int t = 0; t < expected.Length; t++)
        {
            var fk = Monster(sim, FrogKnight.MonsterIdEntry);
            Assert.Equal(expected[t].Shown, fk.Ai.NextMove!.Id, $"turn {t}: shown");
            AssertStep(Forecast(sim.State, fk), expected[t].S1, expected[t].S2, 0, $"turn {t} ({expected[t].Shown})");
            EndTurn(sim);
        }
    }

    public static void Test_V3Forecast_ComputedDamageIsUnknown()
    {
        // WATERFALL_GIANT: PRESSURIZE -> STOMP -> RAM -> SIPHON -> PRESSURE_GUN (damage read from the monster's extra state) -> ...
        var sim = Start(WaterfallGiantBoss.EncounterIdEntry);
        ToDecision(sim);
        var wg = Monster(sim, WaterfallGiant.MonsterIdEntry);
        var gun = (MoveStateDef)wg.Ai.Machine.Get(WaterfallGiant.PressureGunMoveId);
        Assert.True(MoveForecast.IsComputed(gun), "PRESSURE_GUN has a computed damage");
        Assert.True(gun.Intents.OfType<AttackIntent>().Single().HasComputedDamage);
        var stomp = (MoveStateDef)wg.Ai.Machine.Get(WaterfallGiant.StompMoveId);
        Assert.False(MoveForecast.IsComputed(stomp), "STOMP has a constant damage");
        var expected = new (string Shown, string? S1, string? S2)[]
        {
            (WaterfallGiant.PressurizeMoveId, WaterfallGiant.StompMoveId, WaterfallGiant.RamMoveId),
            (WaterfallGiant.StompMoveId, WaterfallGiant.RamMoveId, WaterfallGiant.SiphonMoveId),
            (WaterfallGiant.RamMoveId, WaterfallGiant.SiphonMoveId, null),
            (WaterfallGiant.SiphonMoveId, null, null),
        };
        for (int t = 0; t < expected.Length; t++)
        {
            wg = Monster(sim, WaterfallGiant.MonsterIdEntry);
            Assert.Equal(expected[t].Shown, wg.Ai.NextMove!.Id, $"turn {t}: shown");
            AssertStep(Forecast(sim.State, wg), expected[t].S1, expected[t].S2, 0, $"turn {t} ({expected[t].Shown})");
            EndTurn(sim);
        }
    }

    public static void Test_V3Forecast_WhitelistPinned()
    {
        // one entry in package 1; adding one needs a written argument and a test (ForecastWhitelist summary)
        var e = ForecastWhitelist.Entries.Single();
        Assert.Equal(KnowledgeDemon.MonsterIdEntry, e.MonsterId);
        Assert.Equal(KnowledgeDemon.CurseOfKnowledgeBranchId, e.BranchId);
        Assert.SequenceEqual(new[] { KnowledgeDemon.CurseOfKnowledgeMoveId }, e.MutatingMoves);
        Assert.True(e.Argument.Length > 100, "the entry carries its argument");
        Assert.True(ReferenceEquals(e, ForecastWhitelist.Find(KnowledgeDemon.MonsterIdEntry, KnowledgeDemon.CurseOfKnowledgeBranchId)));
    }

    // ---- random states: correctness under reseed, function of visible state --------------------------------------

    private static readonly string[] AllCharacters = { "IRONCLAD", "SILENT", "DEFECT", "REGENT", "NECROBINDER", Fool.CharacterId };

    private static RunConfig Config(string seed, int r)
    {
        string ch = AllCharacters[r % AllCharacters.Length];
        int asc = r % 2 == 0 ? A10 : 0;
        return ch == Fool.CharacterId
            ? new RunConfig(seed, ch, asc) { Unlocks = UnlockProfile.AllIncludingFool, GameVersion = GameVersions.V0113 }
            : new RunConfig(seed, ch, asc) { Content = ContentFilter.PortedOnly };
    }

    /// <summary>Random playouts (healed below half HP); <paramref name="visit"/> sees every decision point and returns false to stop.</summary>
    private static void Playouts(int runs, int maxSteps, int seed, Func<RunSim, bool> visit)
    {
        for (int r = 0; r < runs; r++)
        {
            var rng = new System.Random(seed * 7919 + r);
            var sim = RunSim.NewRun(Config($"V3F-{seed}-{r}", r));
            for (int step = 0; step < maxSteps && !sim.IsTerminal; step++)
            {
                if (!sim.HasPendingChoice && sim.State.Players[0] is { } p && p.CurrentHp > 0 && p.CurrentHp * 2 < p.MaxHp + 1)
                {
                    p.MaxHp = Math.Max(p.MaxHp, 200);
                    p.CurrentHp = p.MaxHp;
                }
                if (!visit(sim))
                {
                    return;
                }
                var legal = sim.LegalActions();
                if (legal.Count == 0)
                {
                    break;
                }
                try
                {
                    sim.Step(legal[rng.Next(legal.Count)]);
                }
                catch (Exception)
                {
                    break;
                }
            }
        }
    }

    private static bool IsPlayerDecision(RunSim sim)
        => !sim.HasPendingChoice && sim.State.Combat is { IsInProgress: true } cs && cs.CurrentSide == CombatSide.Player
           && sim.LegalActions().Any(a => a.Kind == RunActionKind.EndTurn);

    /// <summary>EndTurn, then on to the next player decision of the same combat (first option at prompts); false when the combat ended.</summary>
    private static bool EndTurnRun(RunSim sim)
    {
        var legal = sim.LegalActions();
        int end = -1;
        for (int i = 0; i < legal.Count; i++)
        {
            if (legal[i].Kind == RunActionKind.EndTurn)
            {
                end = i;
                break;
            }
        }
        if (end < 0)
        {
            return false;
        }
        sim.Step(legal[end]);
        for (int guard = 0; guard < 60 && !sim.IsTerminal; guard++)
        {
            if (sim.State.Combat is not { IsInProgress: true })
            {
                return false;
            }
            if (IsPlayerDecision(sim))
            {
                return true;
            }
            legal = sim.LegalActions();
            if (legal.Count == 0)
            {
                return false;
            }
            sim.Step(legal[0]);
        }
        return false;
    }

    /// <summary>Test-side outcome set (SPEC 2.3; independent of the walker's code): moves reachable from <paramref name="t"/> through branches.</summary>
    internal static HashSet<MoveStateDef> OutcomeSet(MonsterMoveStateMachineDef machine, AiStateDef? t)
    {
        var set = new HashSet<MoveStateDef>(ReferenceEqualityComparer.Instance);
        var seen = new HashSet<AiStateDef>(ReferenceEqualityComparer.Instance);
        var stack = new Stack<AiStateDef>();
        if (t != null)
        {
            stack.Push(t);
        }
        AiStateDef? Res(string id) => string.IsNullOrEmpty(id) ? machine.InitialState : machine.TryGet(id, out var s) ? s : null;
        while (stack.Count > 0)
        {
            var x = stack.Pop();
            if (!seen.Add(x))
            {
                continue;
            }
            IEnumerable<string> ids = x switch
            {
                MoveStateDef => Array.Empty<string>(),
                ConditionalBranchStateDef cb => cb.States.Select(b => b.StateId),
                RandomBranchStateDef rb => rb.States.Select(b => b.StateId),
                _ => Array.Empty<string>(),
            };
            if (x is MoveStateDef move)
            {
                set.Add(move);
            }
            foreach (var id in ids)
            {
                if (Res(id) is { } n)
                {
                    stack.Push(n);
                }
            }
        }
        return set;
    }

    internal static AiStateDef? TargetOf(MonsterMoveStateMachineDef machine, MoveStateDef move)
    {
        string? id = move.FollowUpState?.Id ?? move.FollowUpStateId;
        if (id == null)
        {
            return null;
        }
        return id.Length == 0 ? machine.InitialState : machine.TryGet(id, out var s) ? s : null;
    }

    /// <summary>Entries of this actor in the history: (count, ids in order).</summary>
    private static List<string> Performed(CombatState cs, int actorId)
        => cs.History.MonsterPerformedMoveEntries.Where(e => e.Stamp.ActorId == actorId).Select(e => e.MoveId).ToList();

    private static MonsterState? ById(CombatState cs, int combatId) => cs.Monsters.FirstOrDefault(m => m.CombatId == combatId);

    /// <summary>
    /// Correctness of known steps: in determinized clones (every RNG reseeded) that end the turn without playing, an enemy
    /// that performed its shown move and rolled from its follow-up (new move inside the outcome set: no forced move, stun
    /// or death) shows exactly the predicted step 1, and two turns on step 2.
    /// </summary>
    public static void Test_V3Forecast_RealisedUnderReseed()
    {
        int points = 0, visits = 0, k1Checks = 0, k2Checks = 0, k1Skipped = 0, k2Skipped = 0, known1 = 0, known2 = 0;
        var cycleKinds = new HashSet<string>();
        Playouts(80, 1200, 61, sim =>
        {
            if (visits++ % 4 != 0 || !IsPlayerDecision(sim))
            {
                return true;
            }
            var cs = sim.State.Combat!;
            var probes = new List<(int Id, string Shown, MoveStateDef ShownDef, string? M1, MoveStateDef M1Def, string? M2, int Done)>();
            foreach (var m in cs.Monsters.Take(Caps.Enemies))
            {
                if (!MoveForecast.Compute(cs, m, out var r) || !r.Known1)
                {
                    continue;
                }
                known1++;
                known2 += r.Known2 ? 1 : 0;
                cycleKinds.Add($"{m.MonsterId}:{r.CycleLen}");
                probes.Add((m.CombatId, m.Ai.NextMove!.Id, m.Ai.NextMove!, r.Move1!.Id, r.Move1!, r.Move2?.Id, Performed(cs, m.CombatId).Count));
            }
            points++;
            if (probes.Count == 0)
            {
                return points < 600;
            }
            for (int c = 0; c < 3; c++)
            {
                var clone = sim.CloneDeterminized((ulong)(visits * 3 + c + 1) * 0x9E3779B97F4A7C15UL);
                if (!EndTurnRun(clone))
                {
                    continue;
                }
                var cs1 = clone.State.Combat!;
                var afterFirst = new Dictionary<int, bool>();
                foreach (var p in probes)
                {
                    var m = ById(cs1, p.Id);
                    var done = Performed(cs1, p.Id);
                    bool ok = m != null && m.IsAlive && m.HasAi && !m.Ai.IsMachineReset && m.Ai.NextMove != null
                              && done.Count == p.Done + 1 && done[^1] == p.Shown;
                    if (ok)
                    {
                        // the clone shares the machine and the (possibly unregistered, e.g. STUNNED) move objects
                        ok = OutcomeSet(m!.Ai.Machine, TargetOf(m.Ai.Machine, p.ShownDef)).Contains(m.Ai.NextMove!);
                    }
                    afterFirst[p.Id] = ok;
                    if (!ok)
                    {
                        k1Skipped++;
                        continue;
                    }
                    Assert.Equal(p.M1, m!.Ai.NextMove!.Id, $"{m.MonsterId} (shown {p.Shown}): the realised next move equals step 1 in clone {c}");
                    k1Checks++;
                }
                if (!probes.Any(p => p.M2 != null && afterFirst[p.Id]) || !EndTurnRun(clone))
                {
                    continue;
                }
                var cs2 = clone.State.Combat!;
                foreach (var p in probes)
                {
                    if (p.M2 == null || !afterFirst[p.Id])
                    {
                        continue;
                    }
                    var m = ById(cs2, p.Id);
                    var done = Performed(cs2, p.Id);
                    bool ok = m != null && m.IsAlive && m.HasAi && !m.Ai.IsMachineReset && m.Ai.NextMove != null
                              && done.Count == p.Done + 2 && done[^1] == p.M1;
                    if (ok)
                    {
                        ok = OutcomeSet(m!.Ai.Machine, TargetOf(m.Ai.Machine, p.M1Def)).Contains(m.Ai.NextMove!);
                    }
                    if (!ok)
                    {
                        k2Skipped++;
                        continue;
                    }
                    Assert.Equal(p.M2, m!.Ai.NextMove!.Id, $"{m.MonsterId} (shown {p.Shown}, then {p.M1}): the realised second move equals step 2 in clone {c}");
                    k2Checks++;
                }
            }
            return points < 600;
        });
        Console.WriteLine($"     reseed: {points} combat decision points, {known1} known_1 / {known2} known_2 enemy forecasts; step-1 checks {k1Checks} (skipped {k1Skipped}: forced / stunned / died / combat over), step-2 checks {k2Checks} (skipped {k2Skipped}); {cycleKinds.Count} monster:cycle kinds");
        Assert.True(points >= 300, $"only {points} decision points");
        Assert.True(k1Checks >= 300, $"only {k1Checks} step-1 checks");
        Assert.True(k2Checks >= 100, $"only {k2Checks} step-2 checks");
    }

    /// <summary>Sig as SPEC 2.2 defines it (test side): (type, damage, times, card_count) of every intent at the current modifiers.</summary>
    private static List<(IntentType, int?, int?, int?)> Sig(CombatState cs, MonsterState m, MoveStateDef move)
    {
        var targets = new CreatureState[] { cs.Player };
        return move.Intents.Select(i => PlayerView.Intent(cs, m, i, targets)).Select(v => (v.Type, v.Damage, v.Times, v.CardCount)).ToList();
    }

    private static byte[] ForecastRows(NativeBuffers nb, int j)
    {
        int fw = Schema.ForecastSteps * Caps.EnemyIntents * Schema.ForecastIntentFields.Length;
        int xw = Schema.EnemyForecastXFields.Length;
        var f = nb.All<int>(Buf.EnemyForecast).Slice(j * fw, fw).ToArray();
        var x = nb.All<int>(Buf.EnemyForecastX).Slice(j * xw, xw).ToArray();
        return f.Concat(x).SelectMany(BitConverter.GetBytes).ToArray();
    }

    /// <summary>
    /// Indistinguishability: replacing the shown move by another outcome of the same roll that shows the same intents (the
    /// player cannot tell the two apart) leaves the encoded forecast rows of that enemy byte-identical. Includes a
    /// hand-built THE_INSATIABLE case where the swap is to THRASH_2 / THRASH.
    /// </summary>
    public static void Test_V3Forecast_FunctionOfVisibleState()
    {
        using var nb = new NativeBuffers(1);
        using var nb2 = new NativeBuffers(1);
        int pairs = 0, states = 0, visits = 0;
        var kinds = new HashSet<string>();
        void CheckState(RunSim sim)
        {
            var cs = sim.State.Combat!;
            states++;
            for (int j = 0; j < Math.Min(cs.Monsters.Count, Caps.Enemies); j++)
            {
                var m = cs.Monsters[j];
                if (!m.IsEnemy || !m.IsAlive || !m.HasAi || m.Ai.IsMachineReset || m.Ai.NextMove is not { } shown)
                {
                    continue;
                }
                var machine = m.Ai.Machine;
                var hist = Performed(cs, m.CombatId);
                HashSet<MoveStateDef> o;
                if (hist.Count == 0)
                {
                    o = OutcomeSet(machine, machine.InitialState);
                }
                else if (machine.TryGet(hist[^1], out var pm) && pm is MoveStateDef pmv)
                {
                    o = OutcomeSet(machine, TargetOf(machine, pmv));
                }
                else
                {
                    o = new HashSet<MoveStateDef>(machine.States.Values.OfType<MoveStateDef>(), ReferenceEqualityComparer.Instance);
                }
                if (!o.Contains(shown))
                {
                    continue;
                }
                var sig = Sig(cs, m, shown);
                foreach (var alt in o)
                {
                    if (ReferenceEquals(alt, shown) || !Sig(cs, m, alt).SequenceEqual(sig))
                    {
                        continue;
                    }
                    var status = SlotStatus.Ok;
                    ObservationEncoder.Encode(sim, nb.Slot(0), ref status);
                    var swapped = sim.Clone();
                    var m2 = swapped.State.Combat!.Monsters[j];
                    MonsterLifecycle.SetMoveImmediate(m2, alt, forceTransition: true);
                    var status2 = SlotStatus.Ok;
                    ObservationEncoder.Encode(swapped, nb2.Slot(0), ref status2);
                    Assert.SequenceEqual(ForecastRows(nb, j), ForecastRows(nb2, j), $"{m.MonsterId}: shown {shown.Id} vs indistinguishable {alt.Id} give the same forecast rows");
                    pairs++;
                    kinds.Add($"{m.MonsterId}:{shown.Id}/{alt.Id}");
                }
            }
        }
        Playouts(80, 1200, 67, sim =>
        {
            if (visits++ % 3 == 0 && IsPlayerDecision(sim))
            {
                CheckState(sim);
            }
            return states < 1500;
        });
        Console.WriteLine($"     visible-state: {states} random states, {pairs} indistinguishable pairs checked ({kinds.Count} kinds: {string.Join(" ", kinds.Take(12))})");
        Assert.True(states >= 500, $"only {states} states");
        InsatiableAfterUnregisteredMove();
    }

    /// <summary>
    /// Hand-built: THE_INSATIABLE whose last performed move is unregistered (a STUNNED entry appended to the history), so
    /// the roll may have started anywhere and THRASH / THRASH_2 (same intents, different follow-ups) cannot be told apart:
    /// the forecast must be unknown and identical for both. With the real history (after LIQUIFY) THRASH is identified.
    /// </summary>
    private static void InsatiableAfterUnregisteredMove()
    {
        var sim = Start(TheInsatiableBoss.EncounterIdEntry);
        ToDecision(sim);
        EndTurn(sim); // LIQUIFY performed, THRASH shown
        var cs = sim.State;
        var ins = Monster(sim, TheInsatiable.MonsterIdEntry);
        Assert.Equal(TheInsatiable.ThrashMoveId, ins.Ai.NextMove!.Id);
        AssertStep(Forecast(cs, ins), TheInsatiable.LungingBiteMoveId, TheInsatiable.SalivateMoveId, 4, "THRASH after LIQUIFY");
        var stunned = new MoveStateDef(MoveStateDef.StunnedMoveId, static (_, _, _) => { }, Intents.Stun) { FollowUpStateId = TheInsatiable.ThrashMoveId };
        cs.History.AppendMonsterPerformedMove(cs, ins, stunned, new CreatureState[] { cs.Player });
        var a = Forecast(cs, ins);
        AssertStep(a, null, null, 4, "THRASH after an unregistered move: THRASH_2 shows the same intents");
        var alt = sim.Clone();
        var ins2 = Monster(alt, TheInsatiable.MonsterIdEntry);
        MonsterLifecycle.SetMoveImmediate(ins2, (MoveStateDef)ins2.Ai.Machine.Get(TheInsatiable.Thrash2MoveId), forceTransition: true);
        var b = Forecast(alt.State, ins2);
        AssertStep(b, null, null, 4, "THRASH_2 after an unregistered move");
        Assert.Equal(a.MovesDone, b.MovesDone);
    }
}

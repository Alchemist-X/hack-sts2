using Sts2Sim.Core.Combat.Pipeline;

namespace Sts2Sim.Core.Monsters;

/// <summary>Result of <see cref="MoveForecast.Compute"/> (inputs v3; sim/VEC.md "Inputs v3 fields").</summary>
public struct MoveForecastResult
{
    /// <summary>Step 1 / step 2 (the 1st / 2nd move after the shown one) is predicted; Known2 implies Known1.</summary>
    public bool Known1, Known2;

    /// <summary>The step's move's intents (the def's list, full length); null when the step is unknown.</summary>
    public IReadOnlyList<AbstractIntent>? Intents1, Intents2;

    /// <summary>Moves this monster performed this combat (its entries in the history; STUNNED moves included).</summary>
    public int MovesDone;

    /// <summary>Transitions until the walk returns to the shown move (1..MaxWalk); 0 = no return within MaxWalk known steps.</summary>
    public int CycleLen;

    /// <summary>TESTS ONLY: the predicted moves. The observation encoder must never read them (Test_VecEncoder_NoMoveIds).</summary>
    public MoveStateDef? Move1, Move2;
}

/// <summary>
/// Read-only forecast of a monster's next two moves after the shown <c>NextMove</c> (inputs v3, 2026-11-15; binding
/// spec: scratchpad night/v3/SPEC.md section 2). The walk follows fixed follow-ups (<see cref="MoveStateDef.FollowUpState"/> /
/// <see cref="MoveStateDef.FollowUpStateId"/>, resolved exactly as <c>MonsterAiRuntime.FindNextMoveState</c> resolves them),
/// evaluates a <see cref="ConditionalBranchStateDef"/> only when it is on <see cref="ForecastWhitelist"/> and none of the
/// entry's mutating moves is already on the walk, and stops (unknown) at a random branch, any other conditional, an
/// unresolvable follow-up, or a step move whose damage / hit count is computed by a lambda (it may read hidden monster
/// state). The result is a function of what the player can see: the shown intents, the monster's last performed move,
/// the monster def (bestiary) and whitelisted visible state. When another possible outcome of the last roll shows the same
/// intents as the shown move but would lead to a different forecast, the forecast is unknown (the player cannot tell
/// which one was rolled).
/// Never touches an RNG, never calls GetNextState / ResolveNextState / RollMove, never writes to the monster, its AI
/// runtime, its extra state or the history.
/// </summary>
public static class MoveForecast
{
    public const int MaxWalk = 8;
    public const int MaxBranchHops = 16;
    public const int MaxOutcomes = 32;

    private sealed class Scratch
    {
        public readonly CreatureState[] Targets = new CreatureState[1];
        public readonly List<AiStateDef> Stack = new(16);
        public readonly HashSet<AiStateDef> Visited = new(ReferenceEqualityComparer.Instance);
        public readonly List<MoveStateDef> Outcomes = new(MaxOutcomes + 1);
        public readonly List<MoveStateDef> Candidates = new(8);
        public readonly MoveStateDef?[] Walk0 = new MoveStateDef?[MaxWalk + 1];
        public readonly MoveStateDef?[] WalkN = new MoveStateDef?[MaxWalk + 1];

        public void Release()
        {
            Targets[0] = null!;
            Stack.Clear();
            Visited.Clear();
            Outcomes.Clear();
            Candidates.Clear();
            Array.Clear(Walk0);
            Array.Clear(WalkN);
        }
    }

    [ThreadStatic]
    private static Scratch? _scratch;

    /// <summary>
    /// Forecast for <paramref name="m"/>. False (and <paramref name="r"/> = default) for a dead, non-enemy or AI-less
    /// monster, a reset machine, or no shown move. Otherwise true; MovesDone is always set, the Known flags only when the
    /// preconditions of SPEC section 2.3 hold.
    /// </summary>
    public static bool Compute(CombatState cs, MonsterState m, out MoveForecastResult r)
    {
        r = default;
        if (!m.IsEnemy || !m.IsAlive || !m.HasAi)
        {
            return false;
        }
        var ai = m.Ai;
        var shown = ai.NextMove;
        if (ai.IsMachineReset || shown == null)
        {
            return false;
        }
        string? last = ScanHistory(cs, m.CombatId, out r.MovesDone);
        // 1. the next roll starts from the shown move (not after ForceCurrentState without SetMoveImmediate)
        if (!ReferenceEquals(shown, ai.CurrentState))
        {
            return true;
        }
        // 2. a hidden current move must not be identified by its follow-ups
        var shownIntents = shown.Intents;
        for (int i = 0; i < shownIntents.Count; i++)
        {
            var t = shownIntents[i].IntentType;
            if (t == IntentType.Hidden || t == IntentType.Unknown)
            {
                return true;
            }
        }
        var s = _scratch ??= new Scratch();
        try
        {
            s.Targets[0] = cs.Player;
            Compute(cs, m, ai.Machine, shown, last, s, ref r);
        }
        finally
        {
            s.Release();
        }
        return true;
    }

    private static void Compute(CombatState cs, MonsterState m, MonsterMoveStateMachineDef machine, MoveStateDef shown, string? last, Scratch s, ref MoveForecastResult r)
    {
        // 3. the shown move's identity: the outcomes of the last roll that show the same intents (by reference: a move
        // outside the outcome set was forced by an event the player saw, so it is identified by itself)
        BuildOutcomes(machine, last, s);
        var cands = s.Candidates;
        bool inOutcomes = false;
        foreach (var o in s.Outcomes)
        {
            if (ReferenceEquals(o, shown))
            {
                inOutcomes = true;
                break;
            }
        }
        if (!inOutcomes)
        {
            cands.Add(shown);
        }
        else
        {
            foreach (var o in s.Outcomes)
            {
                if (ReferenceEquals(o, shown) || SigEqual(cs, m, o, shown, s.Targets))
                {
                    cands.Add(o);
                }
            }
        }
        var w0 = s.Walk0;
        int len0 = Walk(cs, m, machine, shown, w0, out int cycle0);
        bool known1 = len0 >= 1;
        bool known2 = len0 >= 2;
        bool sameCycle = true;
        var wn = s.WalkN;
        foreach (var c in cands)
        {
            if (ReferenceEquals(c, shown))
            {
                continue;
            }
            int len = Walk(cs, m, machine, c, wn, out int cycle);
            if (cycle != cycle0)
            {
                sameCycle = false;
            }
            if (known1 && (len < 1 || !SigEqual(cs, m, wn[1]!, w0[1]!, s.Targets)))
            {
                known1 = false;
            }
            if (known2 && (len < 2 || !SigEqual(cs, m, wn[2]!, w0[2]!, s.Targets)))
            {
                known2 = false;
            }
            Array.Clear(wn);
        }
        known2 &= known1;
        r.Known1 = known1;
        r.Known2 = known2;
        if (known1)
        {
            r.Move1 = w0[1];
            r.Intents1 = w0[1]!.Intents;
        }
        if (known2)
        {
            r.Move2 = w0[2];
            r.Intents2 = w0[2]!.Intents;
        }
        r.CycleLen = sameCycle ? cycle0 : 0;
    }

    /// <summary>Moves done by the actor this combat and the id of its last performed move (null: none).</summary>
    private static string? ScanHistory(CombatState cs, int actorId, out int count)
    {
        var entries = cs.History.MonsterPerformedMoveEntries;
        int n = entries.Count;
        count = 0;
        int lastIndex = -1;
        for (int i = 0; i < n; i++)
        {
            if (entries[i].Stamp.ActorId == actorId)
            {
                count++;
                lastIndex = i;
            }
        }
        return lastIndex >= 0 ? entries[lastIndex].MoveId : null;
    }

    /// <summary>SPEC 2.3: the outcome set O of the roll that produced the shown move.</summary>
    private static void BuildOutcomes(MonsterMoveStateMachineDef machine, string? last, Scratch s)
    {
        bool everything;
        if (last == null)
        {
            everything = !AddOutcomes(machine, machine.InitialState, s);
        }
        else if (machine.TryGet(last, out var lastState) && lastState is MoveStateDef pm)
        {
            var t = Target(machine, pm);
            everything = t == null ? true : !AddOutcomes(machine, t, s);
        }
        else
        {
            everything = true; // STUNNED or any unregistered move: the roll may have started anywhere
        }
        if (everything)
        {
            s.Outcomes.Clear();
            foreach (var st in machine.States.Values)
            {
                if (st is MoveStateDef mv)
                {
                    s.Outcomes.Add(mv);
                }
            }
        }
    }

    /// <summary>Adds every move reachable from <paramref name="start"/> through branches (not evaluated); false = give up (too many, or an unknown state type).</summary>
    private static bool AddOutcomes(MonsterMoveStateMachineDef machine, AiStateDef start, Scratch s)
    {
        var stack = s.Stack;
        stack.Add(start);
        while (stack.Count > 0)
        {
            var x = stack[^1];
            stack.RemoveAt(stack.Count - 1);
            if (!s.Visited.Add(x))
            {
                continue;
            }
            switch (x)
            {
                case MoveStateDef mv:
                    s.Outcomes.Add(mv);
                    if (s.Outcomes.Count > MaxOutcomes)
                    {
                        return false;
                    }
                    break;
                case ConditionalBranchStateDef cb:
                    foreach (var br in cb.States)
                    {
                        if (Resolve(machine, br.StateId) is { } t)
                        {
                            stack.Add(t);
                        }
                    }
                    break;
                case RandomBranchStateDef rb:
                    foreach (var br in rb.States)
                    {
                        if (Resolve(machine, br.StateId) is { } t)
                        {
                            stack.Add(t);
                        }
                    }
                    break;
                default:
                    return false;
            }
        }
        return true;
    }

    /// <summary>A state id as FindNextMoveState resolves it: empty -> the initial state, else the registered state (null: the game throws).</summary>
    private static AiStateDef? Resolve(MonsterMoveStateMachineDef machine, string? id)
    {
        if (string.IsNullOrEmpty(id))
        {
            return machine.InitialState;
        }
        return machine.TryGet(id, out var st) ? st : null;
    }

    /// <summary>The state a roll from move <paramref name="move"/> enters first (MoveStateDef.GetNextState then FindNextMoveState); null = the game throws.</summary>
    private static AiStateDef? Target(MonsterMoveStateMachineDef machine, MoveStateDef move)
    {
        string? id = move.FollowUpState?.Id ?? move.FollowUpStateId;
        return id == null ? null : Resolve(machine, id);
    }

    /// <summary>
    /// W(s0) (SPEC 2.2): fills <paramref name="walk"/>[0..len] with s0 and its known successors; returns len (known steps)
    /// and the first k with walk[k] == s0 (0 = none).
    /// </summary>
    private static int Walk(CombatState cs, MonsterState m, MonsterMoveStateMachineDef machine, MoveStateDef s0, MoveStateDef?[] walk, out int cycle)
    {
        walk[0] = s0;
        cycle = 0;
        int len = 0;
        for (int k = 1; k <= MaxWalk; k++)
        {
            var next = Next(cs, m, machine, walk, k - 1);
            if (next == null || IsComputed(next))
            {
                break;
            }
            walk[k] = next;
            len = k;
            if (ReferenceEquals(next, s0))
            {
                cycle = k;
            }
            if (cycle > 0 && k >= 2)
            {
                break;
            }
        }
        return len;
    }

    /// <summary>Next(walk[at], walk[0..at]) of SPEC 2.2; null = unknown.</summary>
    private static MoveStateDef? Next(CombatState cs, MonsterState m, MonsterMoveStateMachineDef machine, MoveStateDef?[] walk, int at)
    {
        var t = Target(machine, walk[at]!);
        for (int hops = 0; t != null && t is not MoveStateDef; hops++)
        {
            if (hops >= MaxBranchHops || t is not ConditionalBranchStateDef cb)
            {
                return null;
            }
            var entry = ForecastWhitelist.Find(m.MonsterId, cb.BranchId);
            if (entry == null || WalkHasAny(walk, at, entry.MutatingMoves))
            {
                return null;
            }
            AiStateDef? chosen = null;
            bool found = false;
            foreach (var br in cb.States)
            {
                if (br.Evaluate(cs, m) > 0f)
                {
                    chosen = Resolve(machine, br.StateId);
                    found = true;
                    break;
                }
            }
            if (!found)
            {
                return null;
            }
            t = chosen;
        }
        return t as MoveStateDef;
    }

    private static bool WalkHasAny(MoveStateDef?[] walk, int at, IReadOnlyList<string> ids)
    {
        for (int i = 0; i <= at; i++)
        {
            string id = walk[i]!.Id;
            for (int j = 0; j < ids.Count; j++)
            {
                if (string.Equals(id, ids[j], StringComparison.Ordinal))
                {
                    return true;
                }
            }
        }
        return false;
    }

    /// <summary>A move with a computed damage or hit count (its lambda may read hidden monster state).</summary>
    public static bool IsComputed(MoveStateDef move)
    {
        var intents = move.Intents;
        for (int i = 0; i < intents.Count; i++)
        {
            switch (intents[i])
            {
                case AttackIntent { HasComputedDamage: true }:
                case MultiAttackIntent { HasComputedRepeats: true }:
                    return true;
            }
        }
        return false;
    }

    /// <summary>
    /// Sig(a) = Sig(b): same intent count and types, then the same hooked views (PlayerView.Intent at the current
    /// modifiers). When either move has a computed intent, types alone decide (conservative: the identity check then
    /// treats the two as indistinguishable, and never evaluates a lambda that may read hidden state for an unshown move).
    /// </summary>
    private static bool SigEqual(CombatState cs, MonsterState m, MoveStateDef a, MoveStateDef b, IReadOnlyList<CreatureState> targets)
    {
        if (ReferenceEquals(a, b))
        {
            return true;
        }
        var ia = a.Intents;
        var ib = b.Intents;
        if (ia.Count != ib.Count)
        {
            return false;
        }
        for (int i = 0; i < ia.Count; i++)
        {
            if (ia[i].IntentType != ib[i].IntentType)
            {
                return false;
            }
        }
        if (IsComputed(a) || IsComputed(b))
        {
            return true;
        }
        for (int i = 0; i < ia.Count; i++)
        {
            if (PlayerView.Intent(cs, m, ia[i], targets) != PlayerView.Intent(cs, m, ib[i], targets))
            {
                return false;
            }
        }
        return true;
    }
}

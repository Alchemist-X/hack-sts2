namespace Sts2Sim.Core.Monsters;

/// <summary>
/// Conditional branches the move forecast (<see cref="MoveForecast"/>) may evaluate (inputs v3, 2026-11-15; sim/VEC.md
/// "Inputs v3 fields", H8). A <see cref="ConditionalBranchStateDef"/> not on this list is written as unknown.
/// An entry is allowed only when its conditions read state the player can see or count (fair-play line: visible state
/// plus the rules and the bestiary), and it lists every move of that monster that can change what the conditions read:
/// when one of those moves is already on the forecast walk before the branch, the branch is not evaluated (the condition
/// would be read on a state that changes before the real transition). Adding an entry needs a written argument like the
/// one below and a test in MoveForecastTests.
/// </summary>
public static class ForecastWhitelist
{
    public sealed record Entry(string MonsterId, string BranchId, IReadOnlyList<string> MutatingMoves, string Argument);

    private static readonly Entry[] All =
    {
        new(KnowledgeDemon.MonsterIdEntry, KnowledgeDemon.CurseOfKnowledgeBranchId,
            new[] { KnowledgeDemon.CurseOfKnowledgeMoveId },
            "The conditions read only KnowledgeDemonExtraState.CurseOfKnowledgeCounter (< 3 -> CURSE_OF_KNOWLEDGE, >= 3 -> SLAP). "
            + "It starts at 0 (CreateExtraState) and its only writer is CurseOfKnowledgeMove (counter++ while the combat is in "
            + "progress); each such move shows the player a choose-a-curse screen, so the counter is the number of curse choices "
            + "the player was shown this combat. Only CURSE_OF_KNOWLEDGE_MOVE changes it."),
    };

    public static IReadOnlyList<Entry> Entries => All;

    public static Entry? Find(string monsterId, string branchId)
    {
        var all = All;
        for (int i = 0; i < all.Length; i++)
        {
            var e = all[i];
            if (string.Equals(e.MonsterId, monsterId, StringComparison.Ordinal) && string.Equals(e.BranchId, branchId, StringComparison.Ordinal))
            {
                return e;
            }
        }
        return null;
    }
}

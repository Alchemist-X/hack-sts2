using Sts2Sim.Core;
using Sts2Sim.Core.Cards;
using Sts2Sim.Core.Registry;

namespace Sts2Sim.Vec;

/// <summary>
/// Static card tags (schema append of 2026-11-14, the Fool observation fields): one row per <c>cards</c> vocabulary id,
/// published once in the schema JSON as <c>"card_tags": {"fields": ["tag_mask"], "rows": [[...], ...]}</c>, like
/// <see cref="CardStatic"/>. <c>tag_mask</c> has bit <c>1 &lt;&lt; CardTag</c> set for every tag of the card (game
/// Entities.Cards/CardTag.cs: None 0, Strike 1, Defend 2, Minion 3, OstyAttack 4, Shiv 5, Wah 6, Cho 7, Ki 8, Shoot 9;
/// published as the enum <c>CardTag</c> under <c>vocab.enums</c>). Shoot / Wah / Cho / Ki are the keywords the Fool's card
/// texts show ("Shoot an Arrow", the melody cards); Strike / Defend / Minion / OstyAttack / Shiv are what other cards
/// count (PERFECTED_STRIKE, ...).
/// <para>
/// Source: the def's <see cref="CardDef.CanonicalTags"/>. The game reads <c>CardModel.Tags</c> (CardModel.cs:2059, which
/// defaults to CanonicalTags); the only override in v0.113.0, KI_WHIP's <c>Tags => [Ki]</c> (KiWhip.cs:154), is static
/// too, and the sim's port puts Ki in CanonicalTags (the content convention). No card's tags change during a run, so a
/// static table is exact. Rows 0 (none) and 1 (unknown) are zero, and so is the row of a card that is not ported
/// (<c>card_static.ported</c> = 0): its tags are unknown, not empty.
/// </para>
/// </summary>
public static class CardTags
{
    public static readonly string[] Fields = { "tag_mask" };

    private static readonly Lazy<int[][]> RowsL = new(Build);

    /// <summary>Row i = cards vocab id i, columns in <see cref="Fields"/> order.</summary>
    public static IReadOnlyList<int[]> Rows => RowsL.Value;

    /// <summary>The tag bits of one def (bit = 1 &lt;&lt; CardTag; None contributes nothing).</summary>
    public static int MaskOf(CardDef def)
    {
        int mask = 0;
        foreach (var tag in def.CanonicalTags)
        {
            if (tag != CardTag.None)
            {
                mask |= 1 << (int)tag;
            }
        }
        return mask;
    }

    private static int[][] Build()
    {
        var names = Vocab.Cards.Names;
        var rows = new int[names.Count][];
        var ported = new HashSet<string>(CardRegistry.AllIds, StringComparer.Ordinal);
        for (int i = 0; i < names.Count; i++)
        {
            var row = rows[i] = new int[Fields.Length];
            if (i <= VocabList.Unknown)
            {
                continue;
            }
            string id = names[i];
            if (ported.Contains(id) && CardRegistry.TryGet(id, out var def) && def is not UnportedCardDef)
            {
                row[0] = MaskOf(def);
            }
        }
        return rows;
    }
}

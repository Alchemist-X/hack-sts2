using System.Runtime.CompilerServices;
using System.Text.Json;
using Sts2Sim.Vec;

namespace Sts2Sim.Tests;

/// <summary>
/// Pinned vocabularies (v0.113.0 migration, 2026-11-14): every published list starts with exactly the list of encoder
/// 3b73317739c650bd (the student checkpoint's library, commit 06a2c25; committed dump
/// sim/specs/vocab/schema-3b73317739c650bd.vocab.json), new ids come after, and no live id is left unpinned.
/// </summary>
public static partial class VecTests
{
    private static string PinnedSchemaDump([CallerFilePath] string source = "")
        => Path.GetFullPath(Path.Combine(Path.GetDirectoryName(source)!, "..", "specs", "vocab", "schema-3b73317739c650bd.vocab.json"));

    public static void Test_Vec_VocabListsKeepTheV0111IdsAndAppendNewOnes()
    {
        using var dump = JsonDocument.Parse(File.ReadAllText(PinnedSchemaDump()));
        var root = dump.RootElement;
        Assert.Equal(VocabPins.V0111EncoderVersion, root.GetProperty("encoder_version").GetString()!);
        string[] Old(JsonElement e) => e.EnumerateArray().Select(x => x.GetString()!).ToArray();
        void Check(VocabList list, string[] old)
        {
            Assert.True(list.Count >= old.Length, $"{list.Kind}: {list.Count} < {old.Length}");
            Assert.SequenceEqual(old, list.Names.Take(old.Length).ToArray(), $"{list.Kind}: the v0.111.0 ids keep their indices");
            Assert.Equal(0, list.Tail.Count, $"{list.Kind}: unpinned live ids {string.Join(",", list.Tail)} (pin them: scripts/vocab_pins.py)");
        }
        foreach (var list in Vocab.Lists)
        {
            Check(list, Old(root.GetProperty("vocab").GetProperty(list.Kind)));
        }
        Check(Vocab.CardVars, Old(root.GetProperty("card_vars")));
        var enums = root.GetProperty("vocab").GetProperty("enums");
        foreach (var list in new[] { Vocab.RestOptions, Vocab.CardRewardAlts, Vocab.ShopCategories, Vocab.PromptItemKinds, Vocab.ItemKinds })
        {
            Check(list, Old(enums.GetProperty(list.Kind)));
        }
        // CLR enums the model embeds: the old member names stay the first members (appended only)
        var published = Vocab.Enums.ToDictionary(e => e.Name, e => e.Values);
        foreach (var e in enums.EnumerateObject())
        {
            var old = Old(e.Value);
            Assert.True(published.ContainsKey(e.Name), $"enum {e.Name} is still published");
            Assert.SequenceEqual(old, published[e.Name].Take(old.Length).ToArray(), $"enum {e.Name}: members only appended");
        }

        // the schema states the pinned prefix sizes (sts2train.features._vocab_widening reads them)
        using var schema = JsonDocument.Parse(Schema.ToJson());
        var prefix = schema.RootElement.GetProperty("vocab_pins").GetProperty("prefixes")[0];
        Assert.Equal(VocabPins.V0111EncoderVersion, prefix.GetProperty("encoder_version").GetString()!);
        var sizes = prefix.GetProperty("sizes");
        foreach (var list in Vocab.Lists)
        {
            Assert.Equal(root.GetProperty("vocab").GetProperty(list.Kind).GetArrayLength(), sizes.GetProperty(list.Kind).GetInt32(), list.Kind);
        }
        Assert.Equal(root.GetProperty("card_vars").GetArrayLength(), sizes.GetProperty("card_vars").GetInt32(), "card_vars");
    }
}

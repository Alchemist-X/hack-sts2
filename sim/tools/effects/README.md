# sim/tools/effects — effect / trigger descriptors

Gives every card, relic, potion and power a fixed-length descriptor of **what it does and when**, one row per
vocabulary id of the vec binding (row i = the id the network already embeds). Design and numbers:
`docs/effect-descriptors-2026-11-14.md`.

```bash
python3 sim/tools/effects/gen_effects.py --version v0.111.0          # ~1.5 s, standard library only
python3 -m unittest discover -s sim/tools/effects/tests              # 33 tests, ~3 s
python3 sim/tools/effects/gen_effects.py --schema schema.json        # also check the vocabularies against a dump of
                                                                     # the binding's schema (sts2vec loader.load().schema_json())
```

Inputs (read-only): `sim/Sts2Sim.Core/**` (definitions; the id vocabularies are rebuilt exactly as
`sim/Sts2Sim.Vec/Vocab.cs` does: registry ids, plus the card catalog), `knowledge/source/<version>/*.jsonl` (official
English text), `overrides.json` (reviewed fixes, 12 entries).

Outputs in `out/<version>/`:

| file | content |
|---|---|
| `manifest.json` | descriptor version, column names, every enum list, source bits |
| `<kind>.json` | `{vocab, fields, rows}`: int rows `[V_kind, 303]`, rows 0 / 1 (none / unknown) zero |
| `<kind>.bin` | the same rows, little-endian int32 (not committed; regenerate) |
| `<kind>_text.json` | 64-d text vector per id (hashed uni+bigrams, fixed per-term random projection) |
| `<kind>_decoded.txt` | every item: text, decoded clauses, parser notes (review aid) |
| `report.md` | coverage, code-vs-text agreement, unparsed / partial lists, a seeded 40-item sample |

Modules: `csharp_scan.py` (class / const / method reader for the defs), `code_effects.py` (hooks -> triggers,
commands -> effects, dynamic vars -> amounts), `text_effects.py` (template rendering and phrase rules),
`descriptor.py` (append-only enums and the row layout), `gen_effects.py` (merge, encode, report).

After a game update: port lands -> `python3 sim/tools/effects/gen_effects.py --version v0.113.0`, read `report.md`
(unparsed / partial lists, agreement table), fix phrase rules first, add an `overrides.json` entry only for one-off
texts, and append (never renumber) enum members in `descriptor.py`.

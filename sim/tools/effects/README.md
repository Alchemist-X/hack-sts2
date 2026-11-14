# sim/tools/effects — effect / trigger descriptors

Gives every card, relic, potion and power a fixed-length descriptor of **what it does and when**, one row per
vocabulary id of the vec binding (row i = the id the network already embeds). Design and numbers:
`docs/effect-descriptors-2026-11-14.md`.

```bash
python3 sim/tools/effects/gen_effects.py                             # v0.113.0 (default), ~2 s, standard library only
python3 -m unittest discover -s sim/tools/effects/tests              # 56 tests, ~3 s
python3 sim/tools/effects/gen_effects.py --explain card:NEUTRALIZE relic:ANCHOR power:*   # descriptors in words
python3 sim/tools/effects/review_set.py [--explain]                  # the Silent review set (658 items) -> review/
python3 sim/tools/effects/review_set.py --review-md                  # review/REVIEW.md from the judgement files
python3 sim/tools/effects/gen_effects.py --schema schema.json        # also check the vocabularies against a dump of
                                                                     # the binding's schema (sts2vec loader.load().schema_json())
```

Inputs (read-only): `sim/Sts2Sim.Core/**` (definitions; the id vocabularies are rebuilt exactly as
`sim/Sts2Sim.Vec/Vocab.cs` does: registry ids, plus the card catalog, in the binding's PINNED order read from
`sim/Sts2Sim.Vec/VocabPins.g.cs` (`--vocab-pins`; the v0.111.0 lists of encoder 3b73317739c650bd, then the ids
v0.113.0 added, then any unpinned live id sorted), so an old id keeps its row across game versions; `--schema` checks
the lists against a dump of the library's schema), `knowledge/source/<version>/*.jsonl` (official
English text), `overrides.json` (reviewed fixes, 12 entries; unchanged by the 2026-11-14 review, every fix there was a rule).

Outputs in `out/<version>/`:

| file | content |
|---|---|
| `manifest.json` | descriptor version, column names, every enum list, source bits |
| `<kind>.json` | `{vocab, fields, rows}`: int rows `[V_kind, 349]` (descriptor v2: the 303 v1 columns unchanged, 46 appended), rows 0 / 1 (none / unknown) zero |
| `<kind>.bin` | the same rows, little-endian int32 (not committed; regenerate) |
| `<kind>_text.json` | 64-d text vector per id (hashed uni+bigrams, fixed per-term random projection) |
| `<kind>_decoded.txt` | every item: text, decoded clauses, parser notes (review aid) |
| `report.md` | coverage, code-vs-text agreement, unparsed / partial lists, a seeded 40-item sample |

Review (`review/`): `review_set.json` (what a Silent A10 run can meet, from the sim's pool data), `judgements_before.json`
(first pass on the v1 tables), `judgements.json` (after the rule fixes; every item whose decoding changed was re-judged),
`REVIEW.md` (counts, every item still incomplete with what is missing). Procedure and numbers: the design note, section
"Review". After a rule change: regenerate, diff `review_set.py --explain` against the previous run, re-judge every
changed item, `--review-md`.

Modules: `csharp_scan.py` (class / const / method reader for the defs), `code_effects.py` (hooks -> triggers,
commands -> effects, dynamic vars -> amounts), `text_effects.py` (template rendering and phrase rules),
`descriptor.py` (append-only enums and the row layout), `gen_effects.py` (merge, encode, report, `--explain`),
`review_set.py` (review set, REVIEW.md).

After a game update: port lands, new ids pinned (scripts/vocab_pins.py) -> `python3 sim/tools/effects/gen_effects.py
--version <new>`, `python3 scripts/analysis/effects_version_diff.py --old <prev> --new <new>` (old ids keep their rows;
every changed row must have a changed text or source), read `report.md`
(unparsed / partial lists, agreement table), fix phrase rules first, add an `overrides.json` entry only for one-off
texts, and append (never renumber) enum members in `descriptor.py`; new columns go after the last one (`row_fields()`
keeps every earlier column's position; a test pins it). A clause the rules cannot decode is emitted as an explicit
`unknown` effect / condition with `c{k}.unknown = 1`, never as a guess.

The model reads these tables with `--inputs-effects` (sim/tools/train, `sts2train.effects`;
docs/model-effects-2026-11-14.md): out/v0.113.0 is the library's current set (`effects.EFFECTS_GAME_VERSION`).

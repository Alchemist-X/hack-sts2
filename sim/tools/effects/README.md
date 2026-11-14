# sim/tools/effects — effect / trigger descriptors

Gives every card, relic, potion and power a fixed-length descriptor of **what it does and when**, one row per
vocabulary id of the vec binding (row i = the id the network already embeds). Design and numbers:
`docs/effect-descriptors-2026-11-14.md`.

```bash
python3 sim/tools/effects/gen_effects.py --version v0.111.0          # ~1.5 s, standard library only
python3 -m unittest discover -s sim/tools/effects/tests              # 72 tests, ~4 s
python3 sim/tools/effects/gen_effects.py --explain card:NEUTRALIZE relic:ANCHOR power:*   # descriptors in words
python3 sim/tools/effects/review_set.py [--explain]                  # the Silent review set (658 items) -> review/
python3 sim/tools/effects/review_set.py --review-md                  # review/REVIEW.md from the judgement files
python3 sim/tools/effects/gen_effects.py --schema schema.json        # also check the vocabularies against a dump of
                                                                     # the binding's schema (sts2vec loader.load().schema_json())
```

Inputs (read-only): `sim/Sts2Sim.Core/**` (definitions; the id vocabularies are rebuilt exactly as
`sim/Sts2Sim.Vec/Vocab.cs` does: registry ids, plus the card catalog), `knowledge/source/<version>/*.jsonl` (official
English text), `overrides.json` (reviewed fixes, 12 entries; descriptor v3 corrected three of them: Accelerant 'other'
instead of power_mod, Confused an unknown cost amount instead of +3, Fan of Knives hit_all, Debilitate N turns x2).

Outputs in `out/<version>/`:

| file | content |
|---|---|
| `manifest.json` | descriptor version, column names, every enum list, source bits |
| `<kind>.json` | `{vocab, fields, rows}`: int rows `[V_kind, 394]` (descriptor v3: the 349 v2 columns unchanged, 45 appended: 36 per-clause + 9 summary; v2 = the 303 v1 columns + 46), rows 0 / 1 (none / unknown) zero |
| `<kind>.bin` | the same rows, little-endian int32 (not committed; regenerate) |
| `<kind>_text.json` | 64-d text vector per id (hashed uni+bigrams, fixed per-term random projection) |
| `<kind>_decoded.txt` | every item: text, decoded clauses, parser notes (review aid) |
| `report.md` | coverage, code-vs-text agreement, unparsed / partial lists, a seeded 40-item sample |

Review (`review/`): `review_set.json` (what a Silent A10 run can meet, from the sim's pool data), `judgements_before.json`
(first pass on the v1 tables), `audit_2026-11-14.json` (independent audit of the v2 tables: fresh samples of 60 + 40),
`judgements.json` (descriptor v3: a strict pass over all 658 items under the auditor's standard, the audit's 100 sample
items re-judged, the items the strict pass found wrong and the rule that fixed each), `REVIEW.md` (counts, every item
still incomplete with what is missing). Procedure and numbers: the design note, sections "Review" and "Descriptor v3".
After a rule change: regenerate, diff `gen_effects.py --explain 'card:*' 'relic:*' 'potion:*' 'power:*'` against the
previous run, re-judge every changed item with the strict rule, `--review-md`.

Modules: `csharp_scan.py` (class / const / method reader for the defs), `code_effects.py` (hooks -> triggers,
commands -> effects, dynamic vars -> amounts), `text_effects.py` (template rendering and phrase rules, including the v3
phrase rules and `_v3_fields`: object type, orb, enchantment, duration, self-cost, set-to amounts), `rules_v3.py` (v3
rules on merged clauses: carrying the text's v3 fields over the code clause, triggers of status / curse cards, X+N
upgrades, referring-back objects), `descriptor.py` (append-only enums, the row layout, `encode_clause_v3`),
`gen_effects.py` (merge, encode, report, `--explain`), `review_set.py` (review set, REVIEW.md). Test fixture
`tests/fixtures/manifest_v2_layout.json` pins the v2 columns and enum lists (v3 must keep them as a prefix).

Descriptor v3 per-clause columns (after the v2 summary block): `obj_mask` (bits over `CARD_FILTERS`: the type /
filter of the cards the clause creates, chooses, upgrades, transforms, enchants, exhausts, plays or prices; `random`
= picked at random), `repeat_upg` (the upgraded repeat), `orb` (`ORB_IDS`, the binding's orbs vocabulary order),
`enchant` (`ENCHANT_IDS`, the binding's enchantments vocabulary order), `duration` / `duration_n` (`DURATIONS`:
this_turn, next_turn, n_turns, this_combat, until_played, until_other, permanent); then the summary columns of the enum
members appended in v3. For a clause other than create_card, `pile` is the pile its object cards come from ("Upgrade
2 random cards in your Draw Pile" -> draw).

After a game update: port lands -> `python3 sim/tools/effects/gen_effects.py --version v0.113.0`, read `report.md`
(unparsed / partial lists, agreement table), fix phrase rules first, add an `overrides.json` entry only for one-off
texts, and append (never renumber) enum members in `descriptor.py`; new columns go after the last one (`row_fields()`
keeps every earlier column's position; a test pins it). A clause the rules cannot decode is emitted as an explicit
`unknown` effect / condition with `c{k}.unknown = 1`, never as a guess.

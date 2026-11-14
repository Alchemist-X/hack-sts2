# Effect descriptors as a model input (2026-11-14)

Branch `model/v0113-effects` = `env/v0113` (game v0.113.0, pinned vocabularies) + `model/inputs-v2` + `model/effects-v1`
+ this wiring. The network can now read what every card, relic, potion and power does ("effect descriptors",
`docs/effect-descriptors-2026-11-14.md`), not only learn an id embedding for it.

## What changed

- **Generator** (`sim/tools/effects/gen_effects.py`): rows follow the binding's pinned vocabulary order
  (`--vocab-pins`, default `sim/Sts2Sim.Vec/VocabPins.g.cs`: the v0.111.0 lists of encoder 3b73317739c650bd, then the
  ids v0.113.0 added, then unpinned live ids sorted), default `--version v0.113.0`. Tables regenerated in
  `sim/tools/effects/out/v0.113.0/`: cards 719, relics 316, potions 69, powers 286 rows; the first 598 / 299 / 66 / 245
  rows are exactly the v0.111.0 lists (checked against `sim/specs/vocab/schema-3b73317739c650bd.vocab.json` and,
  on raven, against a schema dump of the library built from this branch: `--schema` reported the four lists
  identical). `scripts/analysis/effects_version_diff.py` checks old ids across the update (below).
- **Model** (`sts2train.effects`, `model.Policy(inputs_effects=True)`, train `--inputs-effects`; off by default and
  then op for op the model before; composable with `--inputs-v2`):
  `embedding(id) -> embedding(id) + P_kind(enc(descriptor[id]))` for the four kinds, at every read: hand, deck,
  draw / discard / exhaust piles (the bag reads the whole table), card rewards, reward choices (v2), candidates
  (`c_card`), prompt cards (`card32`), shop and reward items (`item_emb`, by kind), prompt relic / potion items, relic
  rows, the treasure relic, event relics and event items (v2), potion rows, player and enemy powers. The per-kind
  tables are computed once per forward (`Policy.id_tables`) and every read goes through `_emb` / `_table` / `_item`;
  `tests/test_effects_model.py::test_no_raw_id_embedding_lookup_outside_the_helpers` fails on a raw lookup elsewhere.
- **Encoder** (`effects.EffectEncoder`, one module for the four kinds + a learned kind embedding): per clause, an
  8-wide embedding per categorical column (sizes from the manifest enums), the referenced power / card id through a
  bias-free linear map (to 16) of the model's own `power_emb` / `card_emb` row (not detached), symlog + presence bit
  of the numeric columns, the bit-mask columns as multi-hot (`filter_mask`: one bit per `trig_filter` member;
  `source`: the `source_bits`); clause MLP (-> 64 -> 64); masked mean and max over the real clauses (`n_clauses`);
  item-level multi-hot columns (`trig:*`, `eff:*`, `kw:*`, ...), `parse_status` embedding, symlog + presence of
  `has_def` / `has_text` / `n_clauses` / `n_dropped`, the 64-number text vector, the kind embedding; MLP (-> 128 ->
  128 = `D_E`). Every column is read by name from the manifest (a permuted manifest gives bit-identical output:
  `test_encoder_reads_columns_by_name`).
- **Zero start.** The outlets `EFFECT_OUTLETS` are bias-free linear layers initialised to zero: `eff_out_cards`
  (128 -> 48), `eff_out_relics` / `eff_out_potions` / `eff_out_powers` (128 -> 32), and **three more than the design
  named**: `eff_out_item_cards` / `_relics` / `_potions` (128 -> 32) for the aliased `item_emb` table (shop, reward
  and prompt items), which is a separate 32-wide table and so needs its own outlet. The residual of the padding row 0
  is held at zero (row 0 means "no item" at many reads). The encoder is initialised normally, so the outlets get
  gradient at the first step (`test_outlets_get_gradient_at_the_first_step`).
- **Tables travel with the model.** `eff_rows_<kind>` (int32 [V, 349]) and `eff_text_<kind>` (float32 [V, 64]) are
  persistent buffers (in the state dict, so in every checkpoint). `ModelSpec.effects` records the column layout,
  descriptor version, game version, source directory and, per kind, rows, a hash of the table and a hash of its id
  list; it is re-synced from the buffers after every `load_state_dict`. Loading keeps the checkpoint's tables; where
  they differ from the library's current tables, `ppo.effects_report` says so (in `ck["effects_report"]`, in the
  eval's `spec_compat.other_differences`, and in the train log on resume). `sts2train refresh-effects CKPT --out NEW`
  replaces them explicitly (same column layout required). Widening a pinned vocabulary widens these buffers: the
  checkpoint's rows are kept, the new ids' rows come from the library's tables.
- **Transplant.** `sts2train transplant-effects CKPT --out NEW [--init-seed 0]`: like `transplant-inputs` (spec check
  against the library, widening first when needed, every old tensor copied, Adam moments kept for old parameters,
  new parameters fresh), prints the parameter counts. Composable both ways with `transplant-inputs`.

## Descriptors across the game update (design point 6)

`python3 scripts/analysis/effects_version_diff.py` (old = `out/v0.111.0`, generated on the v0.111.0 tree; new =
`out/v0.113.0`): for all four kinds the v0.111.0 ids are a prefix of the v0.113.0 list and the columns are the same.
Old ids whose row or text vector changed: 21 cards, 2 relics, 0 potions, 3 powers; every one has a changed official
text and / or a changed `sim/Sts2Sim.Core` source file named after it between 06a2c25 and this branch (no
unexplained change). Example: Memento Mori became a Sly card dealing 19 / 23 to the lowest-HP enemy. Not checked:
whether each changed clause is decoded correctly (the descriptor review covered v0.111.0; the v0.113.0 additions,
e.g. 172 cards with a partial parse, many of them the new character's, were not reviewed).

## Evidence

PROBE_AND_TESTS

## Not verified here

NOT_VERIFIED

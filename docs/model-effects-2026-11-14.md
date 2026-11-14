# Effect descriptors as a model input (2026-11-14)

Branch `model/v0113-effects` = `env/v0113` (game v0.113.0, pinned vocabularies) + `model/inputs-v2` + `model/effects-v1`
+ this wiring. The network can now read what every card, relic, potion and power does ("effect descriptors",
`docs/effect-descriptors-2026-11-14.md`), not only learn an id embedding for it.

## In plain words

Until now the network knew a card, relic, potion or power only by its name tag: one learned vector per id. It had
to discover from play alone that "Neutralize" deals damage and applies Weak, and a card it never saw had a vector
that meant nothing. With this branch, next to that vector, the network also reads a short machine-readable
description of the item, generated from the game's own code and text: when it triggers (on play, at turn start, when
you lose HP, ...), what it does (damage, block, draw, apply a power, ...), to whom, how much (also when upgraded),
which power or card it refers to, its keywords (Exhaust, Ethereal, Retain, ...), plus a 64-number summary of its
text. One small shared encoder turns that description into a vector that is added to the item's own vector wherever
the network looks at the item: in hand, deck and piles, card rewards, the shop, events, relic and potion slots, and
the powers on the player and on enemies. A power the description refers to ("applies Poison") is read through the
network's own vector for that power, so the two stay tied together.

At the moment of the switch nothing changes: the layer that adds the description starts at exactly zero, so the
converted student plays every decision exactly as before (proven below on real decisions of every type). Training
then decides how much of the description to use. Whether it helps is not known yet; the probe below could not tell.

With `--inputs-v2` (the earlier branch) the network also reads the offered reward cards, card costs and numbers
(`card_static`), map routes and the numbers on event buttons. Both switches are off by default and combine.

## How to train with it

Convert the student (or any checkpoint) and resume from the result; the architecture flags travel in the checkpoint:

```bash
uv run --project sim/tools/train sts2train transplant-inputs  student-k20-u4440.pt --out s-v2.pt      # + inputs v2
uv run --project sim/tools/train sts2train transplant-effects s-v2.pt              --out s-v2-eff.pt  # + descriptors
uv run --project sim/tools/train sts2train train --resume s-v2-eff.pt --out RUN ...                   # usual flags
```

A fresh model: `sts2train train --inputs-v2 --inputs-effects ...`. The descriptor tables come from
`sim/tools/effects/out/v0.113.0/` (regenerate with `python3 sim/tools/effects/gen_effects.py`) and are stored in the
checkpoint; when the library's tables change later, a resumed run keeps its own and logs the difference;
`sts2train refresh-effects CKPT --out NEW.pt` takes the new ones. Evaluating an old checkpoint on the v0.111.0 rules
path of this simulator: `STS2SIM_GAME_VERSION=0.111.0 sts2train eval ...` (see "End-to-end evidence" for what that
path does and does not reproduce).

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

### Unit tests (raven, CPU, 2 threads; job `model-wire-t3`, commit 98e8e6d)

`sim/tools/train/tests/test_effects_model.py`: 39 passed. Together with `test_inputs_v2.py`, `test_resume_compat.py`
and `test_smoke.py`: 98 passed, 1 skipped, 2 failed; the 2 failures
(`test_resume_compat.py::test_resume_widened_checkpoint_records_the_widening`, a log-message assertion, and
`::test_student_checkpoint_plays_alike_on_old_ids`, values equal to the printed digits but not bit-equal) fail the
same way on `env/v0113` 55d116c without any of this work (job `model-wire-base`), so they are not caused by the merge.
What the effects tests prove:

- off = the old model (no `eff_*` key; with it on, every old tensor has the same init values);
- the encoder reads columns by name: a manifest whose 349 columns are permuted (rows permuted alike) gives
  bit-identical output;
- **bit-equality at the transplant**: logits, values and both aux heads `torch.equal` between a model and its
  transplant on four batch types (all-zero synthetic; random env-like observations; random observations with every
  card / relic / potion / power id and every reward / shop / prompt item id non-zero in every row; all-zero batches
  with every id non-zero), each without and with `inputs_v2`; the v0.111.0-spec student shape transplanted onto the
  v0.113.0 library (widened first) equals the widened model without descriptors on the same batches;
- every outlet is live (non-zero -> outputs change) and gets gradient at the first step; the encoder gets none
  until the outlets move; the padding row 0 keeps no residual;
- tables: in the checkpoint; spec hashes equal the tables'; a checkpoint whose card table differs from the library's
  keeps its own rows on load and is reported (cards only); `refresh-effects` replaces it and changes nothing else;
  widening keeps the checkpoint's rows and takes the new ids' rows from the library;
- refusals: a second transplant, refresh of a checkpoint without descriptors, resuming a checkpoint without
  descriptors with `--inputs-effects`, tables whose ids are not the library's;
- no bypass: an AST scan of `Policy` finds no read of `card_emb` / `relic_emb` / `potion_emb` / `power_emb` /
  `item_emb` (call, `.weight`, `getattr`, `F.embedding` on a weight) outside the helpers.

Test model (d 32, s 64, depth 1, aux heads, deck counts): 207,072 parameters -> 327,080 with descriptors (+120,008;
the encoder is 89,288 of it and does not depend on the model width, the seven outlets 30,720).

### Probe: do the descriptors carry what the student learned? (design point 7)

`scripts/analysis/effects_probe.py` (raven, job `model-wire-probe`, commit 889f652): the student's card / relic / power
(and potion) embedding rows frozen as targets; the model's own `EffectEncoder` + a linear head per kind fitted on 80 %
of the review-set ids (201 cards, 265 relics, 128 powers, 64 potions), early stopping on an inner 20 % of those, tested
on the held-out 20 %; 5 random splits; descriptor tables of v0.111.0 (the game the student was trained on); held-out
rows hidden from the encoder's reference tables. Mean ± sd over the splits:

| held-out | cards cos / EV | relics cos / EV | powers cos / EV | potions cos / EV |
|---|---|---|---|---|
| mean of the training rows | -0.006 / 0.000 | -0.015 / 0.000 | -0.018 / 0.000 | 0.002 / 0.000 |
| text vector only | 0.006 / +0.001 | -0.013 / -0.002 | -0.010 / +0.001 | 0.023 / -0.000 |
| descriptor encoder | 0.004 / -0.015 | -0.004 / -0.019 | -0.028 / -0.041 | 0.030 / -0.042 |

Early stopping chose step 10 (the first check) in every split for both models: anything fitted beyond that is
memorisation. Without early stopping (600 steps, first run, job `model-wire-t3`) the descriptor model fits the
training rows (cos 0.95-0.998, EV 0.92-0.996) and is worse on held-out ids (EV -0.85 to -1.67).

**Reading: the student's id embedding rows carry no structure a descriptor could predict, because they are still
essentially their random initialisation.** Their mean norm is 0.99-1.01 x sqrt(dim) (nn.Embedding draws N(0, 1), so
an untrained row has norm ~ sqrt(dim)), and the mean |cos| between rows is 0.117 (cards, 48-d) and 0.136-0.142
(32-d kinds), which is what independent random vectors give (about 0.115 and 0.141). The teacher (`teacher-w20a-u13164`,
three times more updates) is the same (norm ratio 0.99-1.03, |cos| 0.117-0.142; held-out EV -0.04 to +0.002). So the
network tells ids apart by their random keys and learns what they mean downstream, not in the rows. Consequences:
the probe cannot say whether a never-seen card would get a sensible embedding from its descriptor (there is no
learned target to compare with), and the descriptors cannot be checked against the student this way; the transplant
starts with zero outlets anyway, so what the descriptors are worth will show only in training. A probe against
something the network does use (for example the candidate scorer's `c_card` projection or per-card policy / value
statistics) would be the next test; not done here.


## Not verified here

- The long end-to-end checks on the real student (equality on real decisions of every type, greedy dev-128 of the
  original vs the transplant, a training smoke with gradient / movement of the new parameters, cost) are agent 2's
  ("e2e"); not run here. The unit tests prove bit-equality on synthetic and random batches only.
- GPU / autocast (bf16) behaviour of the encoder and of `torch.compile` with the encoder: not run (CPU only).
- Teacher-guided start with a descriptor model as student or teacher; `--overlap double` with descriptors: not run.
- The probe found no learned structure in the id rows (see above), so whether descriptors give a never-seen id a
  useful embedding is untested.
- Decoding quality of the v0.113.0 additions (121 cards, 17 relics, 3 potions, 41 powers) was not reviewed; 172 cards
  parse only partially (mostly the new character's), 2 not at all (BEACON_OF_HOPE, JUDGEMENT).
- `scripts/live/nn_twin` with a descriptor model: not exercised.

## Size (the student, on the v0.113.0 library; raven job `model-wire-params`)

| Model | Parameters |
| --- | ---: |
| student k20 u4440 as trained (v0.111.0 library) | 19,655,056 |
| widened to the v0.113.0 library (pinned vocabularies + RewardType) | 19,666,848 |
| + effect descriptors (`transplant-effects`) | 19,786,856 (+120,008) |
| + inputs v2 (`transplant-inputs`) | 20,126,736 (+459,888) |
| + inputs v2 + effect descriptors | 20,246,744 (+120,008) |

The descriptor tables add 8 buffers (4 x int32 [V, 349] + 4 x float32 [V, 64]; about 2 MB) to each checkpoint.
`refresh-effects` on the transplanted checkpoint reported every table unchanged (hashes cards d135e6d5c25f78fb,
relics f56db3321de8905a, potions 340ea920525a4dd8, powers bbd058188eb8f3ba).


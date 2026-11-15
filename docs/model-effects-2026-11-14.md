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
`sts2train refresh-effects CKPT --out NEW.pt` takes the new ones (a layout that only appends, e.g. descriptor version
6 -> 7: `refresh-effects --extend`, which keeps everything learned; docs/model-effects-refresh-2026-11-15.md). On integ/v0113-all the tables are descriptor version 4 (460 columns); a checkpoint with the
version-2 tables of this branch needs `--new-layout` (encoder rebuilt, outlets zeroed); see
docs/status-v0113-2026-11-14.md. Evaluating an old checkpoint on the v0.111.0 rules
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

### End-to-end on the real student (raven, CPU, 3 threads)

Scripts: `scripts/analysis/effects_e2e.sh` (`STAGE=equal` / `STAGE=eval`), `effects_check.py` (`equal`, `cost`,
`compare`), `obs_trace.py`. Checkpoints: base = `student-k20-u4440.pt` (weights 870973d17bd1f6fd, loaded on the
v0.113.0 library, i.e. widened); v2 = `transplant-inputs` of it (638d5c81c1eeafe9); e = `transplant-effects` of it
(4e406f09f284b2e6); v2e = `transplant-effects` of v2 (82eaf85e422fe104, 20,246,744 parameters).

**Equality on real decisions of every type** (job `model-e2e-equal`, commit 486365f): 64 real observations of each of
11 decision types (combat, event, map, prompt, rest, rest_smith, rewards, rewards_macro, shop, shop_remove,
treasure; 704 decisions, 5,630 candidate rows) from a random-play Silent A10 env with the student's macros
(rest, shop, prompt). Logits, value and both aux heads are `torch.equal` for every pair base:v2, base:e, base:v2e and
v2:v2e on every type: max abs difference 0.0 everywhere. (The collector, shared with inputs v2, reaches no bare
card-reward screen with these macros; card picks are covered by rewards_macro.)

**Greedy dev-128 with the rules forced to v0.111.0** (job `model-eval-v111`, commit 017913e; `sts2train eval
--seedset silent-a10-dev-v1 --loop-breaker off --device cpu --threads 3`, `STS2SIM_GAME_VERSION=0.111.0`):

| run | mean progress | per seed vs the pre-migration baseline |
| --- | ---: | --- |
| baseline: original student, pre-migration simulator (`night-inputs-e2e` eval-orig) | 0.489506578125 | - |
| v2e (inputs v2 + descriptors) on this branch, v0.111.0 rules | 0.4932692109375 | 72 identical, 56 differ (16 in result / act / floor / progress) |
| original student (no transplant) on this branch, v0.111.0 rules | 0.4932692109375 | the same 72 identical, the same 56 differ |

v2e against the untransplanted student on this branch: **128 of 128 games identical**: same actions at every
decision, the same win-probability head value at every decision (bit for bit), the same final state hash. So the
transplant (inputs v2 + effect path) changes nothing; the 56 differences from the baseline come from the
environment. 0 wins in all three; paired progress difference of this branch vs the baseline +0.0038 (sd 0.061 over
games).

What differs in the environment (`obs_trace.py`: 9 of the differing seeds replayed with the baseline's own actions
on the pre-migration library, `model/inputs-v2` 4d7c176, and on this branch under `STS2SIM_GAME_VERSION=0.111.0`,
every named observation field compared decision by decision): the first differing seed is D1A10SI005 (actions part
at decision 445, the value head at 439; same result, act and floor). Ignoring the inputs-v2 buffers, which the
original student does not read, the first difference in 8 of the 9 seeds (SI014, SI023, SI036, SI049, SI072, SI088,
SI090, SI099; floors 3 to 14) is the event DOORS_OF_LIGHT_AND_DARK: on the old simulator its option upgrades two
random cards and the event ends; on this branch's v0.111.0 path it plays the v0.113.0 version (a prompt to choose one
card to upgrade). In SI005 the first difference is at decision 439, in the floor-24 elite fight: INFESTED_PRISM's
intents are "attack 9 + a second intent" in the old simulator and "attack 12" here (its moves changed in v0.113.0).
The inputs-v2 buffers show a third one earlier in SI005 (decision 25): PHANTOM_BLADES' value is 9 in the old
simulator and 8 here (the v0.113.0 number). All three are v0.113.0 content that is not keyed on the rules version: `STS2SIM_GAME_VERSION` (like `GameVersions.Use`) switches only the rules keyed on the version
(shuffles, RNG streams, map, shops, event lists, ...); the registries (card, relic, event definitions) stay
v0.113.0's (`GameVersions.Default`). The env branch notes the same thing for its own goldens (env/v0113 877e625,
"v0.113.0 card content on the v0.111.0 path"). So the v0.111.0 path of the migrated simulator reproduces the old game
for 72 of the 128 dev seeds, and the dev-128 comparison cannot be bit-equal to the pre-migration baseline; the
effect path is proven neutral by the same-environment comparison above.

Switch for this: `STS2SIM_GAME_VERSION` or `STS2_GAME_VERSION` (env var, read once per process). On integ/v0113-all
this is the ONE switch of env/v0113-gates (`GameVersions.ProcessDefault`, the fallback of `GameVersions.Current`; both
names accepted, conflicting values fail, unknown values fail; the library prints `sts2sim: rules version 0.111.0 ...`
on stderr when it is not the default; test `V0113KernelTests.Test_V0113_ProcessVersionEnvSwitch`). Note: on the
gated environment the v0.111.0 path reproduces the pre-migration simulator for all 128 dev seeds (frozen copies and
inline gates), so the paragraph above describes model/v0113-effects' older environment only.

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


### Training smoke from the transplant (job `model-smoke`, commit 2769c1a; `scripts/analysis/effects_smoke.sh`)

Two short CPU runs resumed at update 4440 with the same small settings (`--envs 32 --rollout 16 --minibatch 128`,
3 threads, no compile, no AMP): arm v2 = `transplant-inputs` of the student, arm v2e = `transplant-effects` of that
checkpoint. Both ran 3 updates; v2e was then resumed for 2 more (it logged "effect descriptors: the checkpoint's
tables are kept; they equal the library's current tables").

- Losses finite in all 8 updates. The first update is the same in both arms up to float noise (loss -0.0021338 v2 /
  -0.0021363 v2e, approx_kl 1.006e-6 / 0.998e-6, grad norm 1.798 / 1.796): at the transplant the effect path adds
  exactly zero.
- Gradient at the transplant (`effects_grads.py`: policy-gradient + value loss on real decisions of every type):
  every outlet gets a non-zero gradient: `eff_out_cards` 2.49, `eff_out_item_cards` 0.48, `eff_out_item_potions` 0.34,
  `eff_out_item_relics` 0.14, `eff_out_relics` 0.037, `eff_out_powers` 0.030, `eff_out_potions` 0.012 (for scale:
  `card_emb` 1.20, `item_emb` 0.57, `relic_emb` 0.026, `power_emb` 0.032). The encoder's 22 tensors get exactly zero
  at the transplant (the outlets are zero, by design).
- Movement after 5 updates: every outlet moved (max abs change 7e-6 to 1.2e-4; norms 7e-5 to 3.4e-3) and so did all
  22 encoder tensors (max abs change up to 3.0e-5) once the outlets were non-zero.
- Speed: environment steps per second of the 3 comparable updates 20.9 / 25.7 / 28.2 (v2) vs 23.5 / 26.4 / 26.9
  (v2e); the shared server's load moved more than the difference. bench-update (minibatch 128, 6 steps): update
  4,532 ms (v2) vs 4,232 ms (v2e), inference forward at batch 128 1,275 vs 1,180 ms: again load noise, not a speed-up;
  the honest reading is "no difference visible at batch 128".
- Memory: peak RSS of the training process 2,303 MB (v2) vs 2,354 MB (v2e), +51 MB; of bench-update 2,190 vs
  2,238 MB, +48 MB.

### Cost of the effect path (same job, `effects_check.py cost`; models interleaved rep by rep, median of 40)

The effect path's work does not depend on the batch: once per forward it encodes every id of the four kinds
(719 + 316 + 69 + 286 = 1,390 rows) into the residual tables. That step alone (`Policy.id_tables`): 21 ms without
gradient (0.8 ms for the v2 card table without descriptors), 58 ms forward + backward. Whole forward, ms, median
(v2 = inputs v2; v2e = inputs v2 + descriptors):

| decision type | batch of 32: v2 | v2e | single decision: v2 | v2e |
| --- | ---: | ---: | ---: | ---: |
| combat | 382 | 433 | 55 | 84 |
| event | 358 | 378 | 52 | 51 |
| map | 301 | 323 | 62 | 98 |
| prompt | 374 | 397 | 59 | 84 |
| rest | 338 | 362 | 42 | 64 |
| rest_smith | 393 | 443 | 57 | 84 |
| rewards | 340 | 370 | 46 | 79 |
| rewards_macro | 349 | 373 | 74 | 102 |
| shop | 422 | 469 | 79 | 106 |
| shop_remove | 354 | 389 | 54 | 82 |
| treasure | 325 | 351 | 50 | 82 |

So about +20 to +50 ms per forward (+6 to +13 % at batch 32, less at the training batch sizes) and +25 to +36 ms on a
single decision (+40 to +70 %; event decisions show no difference). The server was shared and loaded (load 5 to 12
on 8 cores), so single numbers carry noise; the interleaving keeps the comparison fair. The original student without
any new input: e.g. combat 378 / 41 ms. Not done: caching the residual tables between parameter updates (they only
change when the weights do), which would remove the per-forward cost in evaluation, search and rollouts.

## Not verified here

- Real-decision equality covers 11 decision types with 64 decisions each, collected by random play (not a bare
  card-reward screen: with the student's macros card picks arrive as rewards_macro rows); the dev-128 evaluation
  covers the student's own play on the v0.111.0 rules path only, not on v0.113.0 rules.
- The dev-128 games cannot be compared bit for bit with the pre-migration baseline: the migrated simulator's v0.111.0
  path plays some v0.113.0 content (DOORS_OF_LIGHT_AND_DARK, INFESTED_PRISM's moves, PHANTOM_BLADES' value seen in
  9 traced seeds; the other 47 differing seeds were not traced). That is an environment issue, outside this branch.
- Training: only 5 CPU updates; whether the descriptors help learning or play is untested.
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


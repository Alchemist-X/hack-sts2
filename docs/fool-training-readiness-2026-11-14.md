# The Fool as a training target: readiness (2026-11-14)

Branch `integ/v0113-fool` (not pushed). It merges `fool/int` (the Fool ported into the v0.113.0 simulator) into
`integ/v0113-all` (the model work: inputs v2, effect descriptors, training monitor) and adds what a Fool training run
needs.

## In plain words

- **The trainer can now train on the Fool.** One branch holds the Fool simulator and the newest model. The model has a
  new optional input set, "inputs for the Fool" (`--inputs-fool`): it reads the Fool's arrows (how many are ready, away
  in enemies or destroyed), which melody symbols are lit this turn, Encore and Mythic Form, how many arrows are stuck in
  each enemy and its hit counter, the hit count and calculated number shown on each hand card, and each card's tags
  (Strike, Shoot, Wah, Cho, Ki, ...). The current Silent model can be converted to read them without changing a single
  output (`sts2train transplant-fool`), so training can start from it.
- **The effect descriptors understand the Fool.** The generator has rules for shooting arrows, impaling, dislodging,
  Aim, gaining arrows, melodies and their conditions, Joy / Sadness and tarots (descriptor version 5). Every item a
  Fool run can meet (702) was judged: 575 right, 127 incomplete, 0 wrong. I wrote those rules and judged them myself;
  nobody else has checked them.
- **Nothing old changed.** With the old rules the converted student plays the 128 Silent development games exactly as
  before; with the new rules and the Fool locked, exactly as the gated environment did.
- **Fool baselines.** Two frozen development sets of 128 Fool games (Ascension 0 and 10). A random policy reaches mean
  progress 0.103 (A0) / 0.076 (A10). The Silent student, which has never seen a Fool card, reaches 0.365 (A0) / 0.262
  (A10): most of what it knows about fights and routes transfers, but it dies in Act 1 in 95 of 128 A0 games.
- **What is not proven:** GPU training (only CPU here), any long Fool training, and anything about the simulator beyond
  what the two recorded Fool runs compared (run generation and first turns; no fight replayed decision by decision).

## What a Fool training run needs

From the Silent student (`student-k20-u4440.pt`, not committed):

```bash
T=sim/tools/train/.venv/bin/sts2train          # uv sync --project sim/tools/train --offline
$T transplant-inputs  student-k20-u4440.pt --out s-v2.pt      # model inputs v2 (zero outlets)
$T transplant-effects s-v2.pt  --out s-v2e.pt                 # effect descriptors, the library's v5 tables
$T transplant-fool    s-v2e.pt --out RUN/checkpoints/ckpt-0004440.pt   # inputs for the Fool (4 zero outlets)
$T train --resume auto --out RUN --characters FOOL --ascension 0 \
    --eval-seedset fool-a0-dev-s128 [the usual run flags: --device cuda, --envs, --rollout, --lr, ...]
```

- The input flags travel in the checkpoint (`arch`: `inputs_v2`, `inputs_effects`, `inputs_fool`); passing them again is
  allowed, dropping them is refused ("a resume cannot change the architecture"). Resuming a checkpoint without the Fool
  inputs with `--inputs-fool` is refused with a pointer to `transplant-fool`.
- A fresh model: `--inputs-v2 --inputs-effects --inputs-fool` (any combination; all off = the old model op for op).
- Rules: v0.113.0 is the default (the Fool exists only there); the default profile has the Fool unlocked.
  `STS2_FOOL_LOCKED=1` / `STS2_GAME_VERSION=0.111.0` are regression switches only.
- Evaluation: `$T eval --seedset fool-a0-dev-s128 --checkpoint CK --out OUT --threads 5 --device cpu --loop-breaker off
  --macros all --policy greedy` (the same for `fool-a10-dev-s128`).
- Monitor: on by default; `--diag-all` adds every group. The "use of new inputs" group lists `fool_arrows`,
  `fool_enemy`, `fool_hand`, `fool_tags` next to the v2 and effect outlets (weight norm, output ratio, active share,
  ablation KL, value change; update sizes per outlet).
- `--overlap double` is refused with the Fool inputs (as with v2: the lane rollout copies the version-1 buffers only).
- Descriptor tables: `sim/tools/effects/out/v0.113.0` (version 5, 477 columns). A checkpoint keeps its own tables;
  `sts2train refresh-effects CK --out NEW [--new-layout]` replaces them (v4 -> v5 needs `--new-layout`, which zeroes the
  effect outlets).

## The model inputs for the Fool

| Input (buffer) | Where it enters | Outlet (bias-free, zero-initialised) | Features |
| --- | --- | --- | --- |
| `arrows` [10] | first pre-activation of the global (player / state) token encoder | `fool_arrows` 11 x d | symlog of slots, retrieved, away, destroyed, melody_wah / cho / ki / n, encore_plays_left, mythic_form_upgraded; "has arrow slots" |
| `enemy_arrows` [6, 2] | first pre-activation of each enemy token | `fool_enemy` 3 x d | symlog of impaled arrows and hit counter; "impaled" |
| `hand_calc` [10, 3] | first pre-activation of each hand card | `fool_hand` 11 x d | symlog of hits_preview and calc_value, `var_emb(calc_var_id)` (8), "has a calculated var" |
| `card_tags` (static table) | residual on the card table (every card-id read: hand, piles, deck, rewards, shop, prompts, candidates) | `fool_tags` 16 x 48 | the tag bits (CardTag order: Strike, Defend, Minion, OstyAttack, Shiv, Wah, Cho, Ki, Shoot) |

The tag table is not in the state dict: the model reads the table of the library it runs on (like the static card table
of inputs v2); `check_spec_compat` refuses a Fool model whose checkpoint spec lacks the Fool buffers, the tag table or
the CardTag members, and reports changed tag rows as "other differences". On the student (d = 384) the Fool inputs add
10,368 parameters (4 tensors): 20,264,336 -> 20,274,704.

## Effect descriptors for the Fool (descriptor version 5)

`sim/tools/effects/rules_fool.py` (rules over the text's sentences and the def's tags; same principles as before: never
state something false, unknown markers instead of guesses, rules not per-item patches, only what the player sees).
Appended, nothing renumbered: triggers `arrow_shot`, `impale`, `dislodge`, `melody_gained`; effects `shoot` (the attack
fires a Retrieved Arrow and impales), `dislodge`, `arrow_slot`, `gain_melody`, `extra_hits`, `aim_mod`; conditions
`has_arrow`, `enemy_impaled`, `has_melody` (filter wah / cho / ki), `dislodges_arrow`, `all_melodies`,
`first_play_this_turn`; card filters `shoot`, `wah`, `cho`, `ki`, `tarot`; counts `melodies`,
`sadness_created_this_combat`; family `aim`. The melody tag rule: a card whose def declares Wah / Cho / Ki lights that
Melody when it is the first such card played this turn. Layout: the 460 v4 columns unchanged + 17 summary columns.

Rows that changed (against the merge): only Fool content in the old columns (63 cards, 7 relics, 2 potions, 13 powers,
FERTILIZER included) plus 5 non-Fool cards improved by two general rules on both rule versions: FIEND_FIRE, FLAK_CANNON,
SECOND_WIND, STOKE now count `cards_exhausted`, and PERFECTED_STRIKE's flat +2/3 (false: it is per card containing
"Strike") becomes an unknown per-card count. The v0.111.0 tables keep every old column; the new columns are zero.

### Judgement (strict standard; the rules' author judged them: no independent audit)

Review set: `review_set.py --version v0.113.0 --character FOOL` (`sim/tools/effects/review/review_set_fool.json`):
Fool pool (84 single-player cards), colorless, event, curse and status cards, the 22 tarots and the cards members
create; shared, event, fallback and Fool relics; every potion; the powers members and act monsters apply.
178 items were judged fresh on the v5 tables (every Fool item, every row that changed, every row that differs between
v0.111.0 and v0.113.0, every item without a Silent judgement); the other 524 inherit the Silent strict v4 verdict (their
row is the same on both versions).

| kind | items | right | incomplete | wrong |
| --- | ---: | ---: | ---: | ---: |
| cards | 229 | 197 | 32 | 0 |
| relics | 274 | 222 | 52 | 0 |
| potions | 67 | 60 | 7 | 0 |
| powers | 132 | 96 | 36 | 0 |

The first fresh pass found 15 wrong (DISLIKE_YOU, FLORESCENCE, GROWTH, KI_VERSE, QUIETUS, SERRATED_ARROWS,
TRICK_SHOT, WAH_HAMMER, WAH_SYMPHONY, BOTTLED_SONG, DISLIKE_YOU_POWER, KI_VERSE_POWER, QUIETUS_POWER,
SERRATED_ARROWS_POWER, LOST_LUTE_POWER); each was fixed by a rule and re-judged. Every incomplete item with what is
missing: `sim/tools/effects/review/REVIEW_FOOL.md` (data: `judgements_fool.json`).

## Seed sets (frozen 2026-11-14)

| id (file) | games | seeds | sha256 |
| --- | ---: | --- | --- |
| `fool-a0-dev-v1` (`fool-a0-dev-s128.json`) | 128 | D1A0FO001..128, FOOL, A0 | bcb3228c9e498e126bf722ebadcdb8757cfb4f88ffaaeff990d9c32fa1b7a779 |
| `fool-a10-dev-v1` (`fool-a10-dev-s128.json`) | 128 | D1A10FO001..128, FOOL, A10 | 593b51d1b19c64ae469cebedc271632cc97a85f7a81bdfb486ca02cfc1ff69b7 |

Role `dev` (so training refuses / skips them, `isolation.HOLDOUT_ROLES`); disjoint, as seed texts and as 64-bit run
seeds, from all 1,176 seeds of the 10 existing sets and from each other. No blind set (the user's decision). `FOOL` was
added to the seed-set character lists (`sts2vec.protocol.CHARACTERS`, `sts2eval.seedsets.CHARACTERS`); the default
training mix (`ALL_CHARACTERS`) is unchanged.

## Baselines (CPU, greedy, loop breaker off, macros all; mean progress with a 95 % t interval)

| policy | set | mean progress | median | wins | games ending in act 1 / 2 / 3 |
| --- | --- | --- | ---: | --- | --- |
| random (`sts2vec eval --policy random --seed 0`, macros off) | fool-a0 | 0.1034 [0.0957, 0.1111] | 0.098 | 0 (Wilson 0-2.9 %) | 128 / 0 / 0 |
| random | fool-a10 | 0.0760 [0.0695, 0.0825] | 0.078 | 0 | 128 / 0 / 0 |
| Silent student, transplanted (all three input sets), no Fool training | fool-a0 | 0.3653 [0.3404, 0.3903] | 0.314 | 0 | 95 / 33 / 0 |
| the same | fool-a10 | 0.2615 [0.2433, 0.2797] | 0.275 | 0 | 119 / 9 / 0 |

For scale, the same student as the Silent on its own development set: 0.539 (Fool unlocked profile), 0.542 (locked).
The A0 student evaluation was repeated on the re-transplanted checkpoint: 128 / 128 games identical.

## Gates

| gate | result |
| --- | --- |
| C# build + full suite (with the v0.113.0 recordings) | 0 errors; 1,658 passed, 0 failed (RecordingParity 62HT28MSUWTR 165 identical / 37 not comparable) |
| vec pytest | 136 passed |
| trainer pytest (merged tree, before the Fool inputs) | 459 passed, 2 failed, 1 skipped: preset sizes in `test_inputs_v2` (+224 from the 28 Fool card_vars; aligned with `test_smoke`), `test_runlog::test_cli_refuses_large_preset_on_cpu` (fails on both source commits, known) |
| trainer pytest (final code) | 476 passed, 3 failed, 1 skipped; two failures were tests pinning the old spec contract (`test_fool_encoder_compat`: a spec now records the Fool buffers; `test_resume_compat`: + the CardTag members), updated and re-run (those two files: 32 passed); the third is the known `test_runlog` failure. The whole suite was not re-run after that test-only change |
| vec pytest (final) / eval seed-set tests | 136 passed / 15 passed (the two new frozen sets pinned) |
| new tests | `tests/test_inputs_fool.py` 19 passed (bit-equality on Fool decisions with non-zero Fool fields, plain and with v2 + effects with non-zero outlets; a gradient reaches each outlet and each outlet changes the outputs; refusals; monitor lists the outlets; transplanted Fool run trains and resumes); effects generator 89 OK (`V5FoolRules`); trainer effect tests 43 passed |
| transplant | student 19,667,104 -> v2 20,126,992 -> v2 + effects (v5) 20,264,336 -> + Fool 20,274,704 parameters |
| bit-equality on real decisions (`effects_check.py equal`, 64 per type) | Silent A10: 11 decision types, all pairs bit-equal (student vs v2, v2+effects, v2+effects+Fool, Fool only). Fool A0: 11 types bit-equal; non-zero Fool fields in combat (arrows and hand_calc in all 64) and prompts; enemy_arrows non-zero in only 1 of these decisions (the unit test covers 24 with impaled enemies). Final checkpoint (latest tables): bit-equal on Fool decisions |
| old rules, 128 games vs `evalcmp/v0111-base` | 128 identical (0 hash-only, 0 actions), mean 0.489506578125 = base |
| new rules `STS2_FOOL_LOCKED=1`, 128 games vs `gates/fin-eval2-v113` | 128 identical, mean 0.542365390625 = base |
| training smoke, Fool A0, CPU (`night/fool/modelwork/smoke.sh`: 32 envs x 16 steps, minibatch 128, `--diag-all`) | (A) from the transplanted student (all three input sets): updates 4440 -> 4443 -> 4445 in two sessions (resume works), losses finite; monitor fields in metrics.jsonl: 132 `by_type.*`, 133 `inputs.*`, 107 `upd.*`, 3 `sys.*`; the four Fool outlets have non-zero training gradients (`upd.in.fool_*.grad_norm` at the last update: arrows 0.0137, enemy 0.0367, hand 0.0058, tags 0.148) and moved (max abs 1.4e-4 / 1.7e-4 / 1.2e-4 / 1.4e-4); active shares arrows 0.32, hand 0.058, enemy 0.014, tags 0.11. The offline gradient check at the start point (`effects_grads.py --set all --character FOOL --ascension 0`, 32 random-play decisions per type) gives fool_arrows 0.052, fool_hand 0.024, fool_tags 1.07 and fool_enemy 0 (those decisions had no impaled enemy); of all new tensors only `eff_enc.ref_proj.trig_power` did not move. (B) a randomly initialised small preset with all three input sets (1,420,302 parameters): updates 1 -> 3 -> 5 in two sessions, losses finite, the same monitor fields, every Fool outlet non-zero after training |

The two 128-game gates ran on the checkpoint transplanted with the tables of commit 3ff995c; the final checkpoint
(`refresh-effects` to the tables of b7e3014, same layout) differs only in descriptor table contents behind zero outlets,
and is bit-equal to the student on Fool decisions.

## What is proven and what is not

Proven (CPU, this Mac): the merge is green; the Fool inputs and the v5 descriptors are function-preserving on the
student (bit-equal outputs, identical 128-game plays on both old rule sets); every new outlet gets a gradient and moves
in a short Fool run; runs resume.

Not proven: GPU (CUDA / MPS) training and evaluation paths; the in-training evaluation on a Fool seed set (`--eval-every`
was 0 in the smoke; the standalone `sts2train eval` on the Fool sets works); any learning beyond a few updates; the
simulator's Fool fights against the real game beyond the recordings (no fight replayed decision by decision; arrow slots
are not in the 0.4.x recordings); the descriptor judgement by anyone but its author.

## Commits

e171c90 merge fool/int; 6d99590 tables regenerated; 452e5a2 trainer --inputs-fool, transplant-fool, monitor, seed sets;
3ff995c descriptor v5 rules; b7e3014 Fool review and the rules its first pass needed; then this document, the
`effects_grads.py --set/--character` option and the two test updates. Work files (not committed): the scratchpad
`night/fool/modelwork/` (checkpoints `ckpt/s-final.pt` = the converted student with the final tables, evaluation
directories `ev-*`, `base-random-*`, `equal-*.json`, `smoke/`).

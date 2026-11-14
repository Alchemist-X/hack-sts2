# Model inputs version 2 (2026-11-14)

Branch `model/inputs-v2` (from `06a2c25`, the code the k20 student was trained with; game rules v0.111.0, library
encoder `3b73317739c650bd`). Work package WP5 / WP5b of `tmp/takeover-audit-2026-11-10/design/p2-information.md`.

Outside combat the network was nearly blind: on the rewards screen the offered cards were not in its input, a card
candidate was only a card-id embedding, and `card_static`, `reward_choices`, `map_routes` and `event_option_values` were
published by the environment and never read. Version 2 reads them. It is a new input version of the same network:

- **Off by default.** `TrainConfig.inputs_v2` / `train --inputs-v2` / `Policy(inputs_v2=True)`; part of the
  checkpoint's `arch` (a `MODEL_FLAGS` member, like `--deck-counts`). With it off the code runs the old operations in
  the old order; no parameter, buffer or state-dict key changes, and the preset sizes are unchanged.
- **Function-preserving.** Every new path ends in a zero-initialised linear outlet (`model.V2_OUTLETS`). A transplanted
  version-1 checkpoint computes bit-identical logits, values and aux heads until training moves the outlets.
- **Nothing renumbered.** No vocabulary id, enum value, buffer or column changed; the three buffers were already in the
  schema (appended 2026-11-04). `check_spec_compat` still accepts the student (identical inputs).

## What the model reads, per decision type

"card table" below = `card_emb` (version 1) or `card_emb + W_static · f(card_static)` (version 2; `W_static` starts at
zero). `f` = symlog of cost / upgraded cost / star cost / max upgrade / damage / block / hits (base and upgraded) / the
first four dynamic var values (base and upgraded), `ported`, `upgrade_known`, one-hot type / rarity / target, keyword
bits (base and upgraded), and the four var ids through the shared `var_emb`.

| Decision | Before (version 1) | After (version 2, added) |
| --- | --- | --- |
| Combat | hand rows through the card encoder (id embedding, type, target, rarity, enchant, affliction, 4 vars with base values, upgrade, costs, keywords, playability, effective damage / block); piles and deck as bags of card-id embeddings; map as one mean | every card-id read (hand, piles, deck, PlayCard candidates, prompt cards) uses the card table, so cards seen rarely still carry their numbers; the map token carries the current node's route summary (the value sees it) |
| Rewards screen (TakeRewardCard / TakeRewardAlternative macros) | the offered cards absent from the state; a candidate = kind, A/B, its card-id embedding, deck copies; REROLL vs SACRIFICE only by index | `reward_choices`: every offered card through the **hand's card encoder** (cost, type, rarity, target, vars and values, upgrade, keywords) + alternative id, reward index, option; the set is pooled into the card-reward token (state, value: offers compared with each other and with the deck token in the trunk); each macro row gathers its own `reward_choices` row (`option_index`), so the alternative's id (REROLL / SACRIFICE) is now on its row |
| Opened card screen (PickRewardCard / RewardAlternative incl. Skip) | `card_reward` rows through the card encoder, gathered by PickRewardCard; alternatives by their id | the same, with the card table |
| Map (Travel) | per node: point type, visited / current / legal, quest, children, row / col; one mean over the map; a Travel row gathers its destination node | `map_routes` per node into the node encoder (elites min / max to the boss, rest sites and shops reachable, distance to the boss, boss reachable), so a Travel row sees the routes through its destination; the map token adds the current node's routes |
| Shop | items through `item_emb` (one table aliased across card / relic / potion ids); a removal macro row (BuyEntry, B = deck row) = its card-id embedding | card items also read the card table (`v2_shop_card`); a removal macro row gathers its **deck row** (card table, enchantment, affliction, upgrade level, enchant amount) |
| Rest site (SMITH macro rows, ChooseRestOption with B = deck row) | the card-id embedding only (upgrade level invisible) | gathers its deck row (upgrade level, enchantment, card table incl. the upgraded numbers) |
| Event | option = hash of its text key + relic + flags + ordinal | + the numbers on the button (`value_n`, first three values, `item_n`) and up to two named items (kind; card table / relic / potion / enchantment / affliction embedding) |
| Prompts (PromptSelect) | card options via `card32(card_emb)`; relic / potion via `item_emb` | card options via `card32(card table)` |
| Treasure, rewards claims, everything else | unchanged | the card table where a card id is read |

Not read, still (out of scope or not asked): enemy move patterns, move history and anything about the past (no memory);
`ally_powers`, `global_x`, `hand_x`, `draw_marked`, `discard_order`, `exhaust_order`; `prompt_site_hash`,
`enemies.uid`, `cand.target_uid`; relic, potion and power effects (ids only); the PromptSelect ↔ hand-slot link of
HandSelect prompts; relic / potion shop and reward items still go through the aliased `item_emb` (only card items got
the card-table link); `rewards` rows of special-card rewards still use `item_emb`; relics / powers / rewards / shop /
prompt options are still pooled to one vector each (only hand, enemy and potion rows are trunk tokens).

The static card table is the library's: `card_static` is not in the state dict; a version-2 model loads the table of
the library it runs on (`ppo.load_checkpoint` with a library; `check_spec_compat` reports a changed table under
"other differences"), so after a game update the model reads the new numbers.

## Size

| Model | Parameters |
| --- | ---: |
| student (d 384, state 768, depth 8, 8 heads, deck counts, aux heads), version 1 | 19,655,056 |
| the same, version 2 | 20,114,944 (+459,888 = +2.34 %, in 10 new tensors) |

New tensors (d = 384): `v2_rc_cand` and `v2_rc_pool` 384 × 384 each, `v2_event` 275 × 384, `v2_deck_cand` 66 × 384,
`v2_shop_card` 48 × 384, `v2_route_cur` 7 × 384, `v2_route` 6 × 32, `v2_static` 113 × 48 and the inner
`v2_rc_alt` 18 × 384 + bias (normal init; it reaches the outputs only through the zero outlets).

## Evidence (raven, CPU, commit see "Commits")

1. **Unit tests** `sim/tools/train/tests/test_inputs_v2.py` (19 passed, 1 skipped): off = version 1 (no new key, same
   preset sizes, same init draws); a version-1 model and its transplant are bit-identical (`torch.equal` on logits,
   values, aux heads) on real observations of combat, rewards-screen macros, map, shop with removal macros, rest site
   with SMITH macros, event and prompt decisions from a random-play env with macros rest,shop,prompt (the opened card
   screen is reached only after a REROLL and is skipped when random play does not reach it); every outlet, made
   non-zero, changes the outputs at the decision types it serves (so every new input is wired); the Adam state carries
   over; a transplanted run resumes, the outlets move, it resumes again; v1 teacher → v2 student and v2 teacher → v1
   student kick runs work; refusals (v1 checkpoint resumed with --inputs-v2, a v2 spec without a v2 buffer or without
   the card table, a second transplant).
2. **The student.** `scripts/analysis/inputs_v2_check.py equal` on 64 real decisions per type (Silent A10 random play,
   the checkpoint's macros): logits, values and both aux heads **bit-identical**
   (`torch.equal`, max abs difference 0.0, same argmax) at all 11 decision types random play reached: combat (587
   candidate rows), rewards screen (230) and rewards screen with TakeRewardCard macros (334), map (202), shop (642) and
   shop with removal macros (1,561), rest site (497) and rest site with SMITH macros (953), event (192), prompt (426),
   treasure (97). The opened card screen was not reached by random play. Student 19,655,056 params, weights
   `870973d17bd1f6fd`; transplant 20,114,944 params, weights `5b7ebd8d1ea352f1`.
3. **Greedy dev-128** (`silent-a10-dev-v1`, loop breaker off, the checkpoint's macros rest,shop,prompt, cpu, same
   commit): original **0.4895**, transplant **0.4895**; all 128
   games identical in result, act, floor and progress (`compare.json`: identical true, 0 differing games). The original's
   run on this commit is also identical, game for game, to the earlier CPU run of the same checkpoint on the old code
   (raven `diag-audit-s128/tmp/audit/student-dev128-plain`, 0.489506578125): version 1 is unchanged end to end. Wall
   time 1,625 s (original) and 1,446 s (transplant) at 3 threads on a shared box.
4. **Learning.** (`scripts/analysis/inputs_v2_smoke.sh`, cpu, 3 threads, 32 envs x 16 steps, minibatch 128, from update
   4440 of the student). Gradients at the transplant point, policy-gradient + value loss on 32 real decisions per type:
   every outlet gets a non-zero gradient (L2 norm: `v2_rc_cand` 8.22, `v2_static` 5.43, `v2_rc_pool` 2.41,
   `v2_shop_card` 1.54, `v2_route` 0.370, `v2_route_cur` 0.256, `v2_event` 0.0259, `v2_deck_cand` 0.00112; old tensors
   for scale: `c_card` 2.47, `card_emb` 1.18, `node_mlp.l1` 0.96); the inner `v2_rc_alt` has zero gradient at that
   point, as designed. After 5 updates (3 in the first session, then a resumed session of 2) every new tensor moved
   (max abs change: `v2_static` 1.7e-4, `v2_route_cur` 1.6e-4, `v2_route` 1.3e-4, `v2_rc_pool` 1.2e-4, `v2_rc_cand`
   1.0e-4, `v2_event` 6.6e-5, `v2_shop_card` 4.3e-5, `v2_rc_alt` 9e-6, `v2_deck_cand` 1.1e-9, the last because few
   shop / SMITH macro decisions occur in 512-step windows). All losses finite; the resume continued at update 4444. The
   v2 run's first-update loss, entropy and grad norm equal the v1 run's to 3-4 digits (-0.002460 vs -0.002474, 0.47261
   vs 0.47256, 2.830 vs 2.823): the first rollout is the same policy; the small differences come from the outlets
   moving within the first update's minibatches.
5. **Full train suite** (`scripts/test_remote.sh --suites train`): SUITE_RESULT

## Cost

CPU only (raven, 3 threads, shared with other jobs, so +-15 % noise between repeats); no GPU was used.

| Measure (student architecture) | Version 1 | Version 2 |
| --- | ---: | ---: |
| `bench-update`, PPO update, ms per minibatch of 128 (two runs) | 5,265 / 6,255 | 5,350 / 6,427 (+2 to +3 %) |
| `bench-update`, rollout forward, ms per batch of 128 (two runs) | 1,570 / 1,801 | 1,644 / 1,921 (+5 to +7 %) |
| training smoke, `t_update_s` per update (512 samples) | 13.7-14.5 | 15.7-17.5 |
| training smoke, `t_infer_s` per update | 5.3-7.1 | 6.7-9.2 |
| greedy dev-128 eval wall time | 1,625 s | 1,446 s |
| rollout store per sample | 27 version-1 buffers | + `reward_choices` 1,600 B, `map_routes` 2,520 B, `event_option_values` 288 B |

Expect a few percent more GPU time per update; the A100 number is not measured (run `bench-update --device cuda
--inputs-v2` there).

## How to use

```bash
# convert a version-1 checkpoint (it must pass the model-input check against the installed library, as --resume)
uv run --project sim/tools/train sts2train transplant-inputs tmp/ckpt/student-k20-u4440.pt --out RUN/checkpoints/ckpt-0004440.pt
# evaluate it (same results as the original until it trains)
uv run --project sim/tools/train sts2train eval --seedset silent-a10-dev-v1 --checkpoint RUN/checkpoints/ckpt-0004440.pt --loop-breaker off
# train on: the checkpoint's config (inputs_v2 true) is the base, flags given here override it
uv run --project sim/tools/train sts2train train --resume auto --out RUN ...
# a fresh version-2 run (zero outlets from the start)
uv run --project sim/tools/train sts2train train --inputs-v2 ... --out NEWRUN
```

- The transplant keeps counters, RNG states and the config; it sets `config.inputs_v2` and writes the record under
  `"transplant"` (source, weights hashes, new tensors, `init_seed`, optimizer note).
- **Optimizer:** every old parameter keeps its Adam moments and step count; the new parameters have no state, so Adam
  starts them fresh (zero moments, step 0, full bias correction) at their first update. Chosen because the old moments
  are the trained run's and the new parameters have no history; with Adam the first steps of a zero-moment parameter
  are about lr in size, so the outlets start moving at once (the smoke shows the size).
- Resuming a version-1 checkpoint with `--inputs-v2` is refused with a pointer to `transplant-inputs`; a version-2
  checkpoint resumes only as version 2 (architecture rule).
- Teacher-guided start: student and teacher may read different input versions; the rollout store holds the union of
  their buffers and each model reads its own.
- Not supported: `--overlap double` with a version-2 model (refused; the lane rollout copies the version-1 buffers).
  `scripts/live/nn_twin` passes the model's buffers when the twin's observation carries them (not exercised here).
- Gradient flow at the first step: only the outlets receive gradient (their inputs are non-zero); the inner
  `v2_rc_alt` gets gradient once `v2_rc_cand` / `v2_rc_pool` are non-zero (after the first update). The inputs also
  feed back into the old encoders only through the outlets, so the old parameters' gradients are unchanged at step 0.

## Commits

COMMITS

# Model inputs v3, package 1 (2026-11-15)

Branch `v3/model` (owner M of the inputs-v3 workflow; base `train/fool-arms` @ 509d552 + the common skeleton commit).
Design: the workflow's DESIGN.md (an audit showed the network already reads almost everything on screen; what it lacks is
what an expert predicts or adds up); binding interface: the workflow's SPEC.md (§1 buffers, §4 derived features, §5 model
wiring). The C# encoders of buffers 46-48 (owners F, X) and the derived features (owner D) are on other branches; this
page describes the model side and is completed by the integrator after the merge.

The goal is Ascension 10 with the Fool: 45 of 128 evaluation games die at the Act-2 boss. Inputs v3 give the network
the enemies' next moves when the rules fix them, what ending the turn now will cost, and a few sums an expert does in
their head (can this card kill that enemy, how much damage and block fit in this turn's energy).

- **Off by default.** `TrainConfig.inputs_v3` / `train --inputs-v3` (`--no-inputs-v3`) / `Policy(inputs_v3=True)` /
  `bench-update --inputs-v3`; a `MODEL_FLAGS` member, part of the checkpoint's `arch`. Composable with every other flag
  (`--inputs-v2`, `--inputs-effects`, `--inputs-fool`, `--deck-counts`, `--aux-heads`, any depth); it does not need
  `--inputs-fool` (the derived hit counts then come from `hand.hits`). With it off no module, buffer or input exists and
  the forward pass is the old one op for op (checked: torch.equal logits, values and aux heads against the 509d552 code
  on the same weights and inputs, for the plain, the live and the smoke architecture). Preset sizes unchanged.
- **Function-preserving.** Every new path ends in a bias-free zero-initialised linear outlet (`model.V3_OUTLETS`). A
  transplanted checkpoint computes bit-identical logits, values and aux heads until training moves the outlets.
- **Nothing renumbered.** The three buffers are appended after `hand_calc` (45) as 46-48; no column, enum or vocabulary
  changes. `check_spec_compat` accepts every older checkpoint spec unchanged (the new buffers are not inputs of a model
  without the flag).

## Inputs

| Buffer | Shape | Normalisation | Enters |
| --- | --- | --- | --- |
| 46 `enemy_forecast` | int32 [6, 2, 3, 4]: [enemy][step 1-2][intent][type, damage, times, card_count] | per step and intent slot: `intent_emb(type)` (the existing 8-wide table, shared) + symlog(damage, times, card_count), multiplied by `slot < intent_n_k` → 2·3·11 = 66 | `v3_enemy` |
| 47 `enemy_forecast_x` | int32 [6, 6]: known_1, known_2, intent_n_1, intent_n_2, moves_done, cycle_len | known_1, known_2 raw; symlog(moves_done), symlog(cycle_len), cycle_len > 0 → 5 | `v3_enemy` |
| 48 `combat_x` | int32 [7]: valid, eot_blockable, eot_unblockable, turn_start_hp_loss, hp_after_eot, hp_after_enemy_turn, eot_sources_n | valid raw, symlog of the six others, dies = valid and hp_after_enemy_turn ≤ 0 → 8 | `v3_global` |
| derived `budget_features` (python) | global [B, 4], per enemy [B, E, 2] | normalised by `sts2train.derived` | global part → `v3_global`, per enemy → `v3_enemy` |
| derived `pair_features` (python) | [B, C, 5] per candidate | normalised by `sts2train.derived` | `v3_pair` |

Enemy rows of the forecast follow the `enemies` rows. The forecast is written only for steps the rules fix (fixed
follow-ups, whitelisted conditional branches on visible state); a step behind a random branch is unknown (`known_k = 0`,
row zero). `combat_x` is written only on the player's side of a combat (else all zero). Sources and estimates: sim/VEC.md
(the v3 forecast / combat_x sections) and SPEC §2-§3.

## Outlets

| Outlet | Shape (in → out) | Added to |
| --- | --- | --- |
| `v3_enemy` | 73 = 71 forecast + 2 budget → `enemy_mlp.l1.out_features` (d) | each enemy token's first pre-activation |
| `v3_global` | 12 = 8 combat_x + 4 budget → `global_mlp.l1.out_features` (d) | the global (player / state) token's first pre-activation |
| `v3_pair` | 5 → d | each candidate's pre-activation `pre` (after the deck-count and v2 terms) |

`Policy._mlp_plus(mlp, x, *extras)` adds the extras in order (Fool extra first, v3 second); with one extra it is the old
operation sequence, with v3 the old sum gets `+ 0` at the switch. Parameters added: (73 + 12 + 5) · d (2,880 at d = 32,
8,640 at d = 96). The outlets are built last (`_init_v3` after `_init_fool`), so every other parameter keeps its init
draws and Adam state re-indexes by position. `_init_v3` refuses a spec without the three buffers, with other columns, or
with row counts that do not follow `enemies` / `enemy_intents`, and resolves the AllEnemies value of `TargetType` for
`derived.pair_features`. The model calls `derived` through the module (`derived.budget_features(...)`), so tests
monkeypatch it.

## Converting a checkpoint

```bash
uv run --project sim/tools/train sts2train transplant-v3 CHECKPOINT OUT        # or: ... CHECKPOINT --out OUT
uv run --project sim/tools/train sts2train train --resume auto --out RUN ...  # RUN/checkpoints holds OUT
```

`ppo.transplant_v3_checkpoint`: the checkpoint must pass `check_spec_compat` against the library (with its own v2 /
Fool flags; a widened checkpoint is widened first), the static card and tag tables are re-read from the library when
those flags are on, the effects record is copied, the spec gains the V3_BUFFERS' shapes and columns (`ppo.v3_spec`;
SpecMismatch for a library without them), the config gains `inputs_v3`, Adam moments of old parameters are kept (the
outlets start fresh), and the record is stored under `"transplant_v3"`. Refused: a checkpoint that already reads v3,
a non-zero outlet in the target, any extra / missing / reshaped tensor. Resuming a non-v3 checkpoint with
`--inputs-v3` (or the reverse) is refused with a hint to convert first.

## Monitor

`Policy.zero_outlets` lists the three outlets; `diagnostics.OUTLET_BASE`: `v3_enemy` → `enemy_mlp.l1`, `v3_global` →
`global_mlp.l1`, `v3_pair` → `c_state` (a proxy: the state's term of every candidate pre-activation, `PROXY_BASE`).
`find_outlets`, the `in.v3_*` parameter groups and `OutletProbe` (active_frac, out_ratio) report them like the Fool
outlets.

## Tests

`sim/tools/train/tests/test_inputs_v3.py` (SPEC §7.3 a-h): off = unchanged; transplant bit-equality on real Fool A10
decisions with non-zero v3 buffers for the plain and the live arch (v2 + effects + Fool + deck_counts + aux_heads +
depth 1, those outlets made non-zero), with `derived` as it is and monkeypatched to non-zero outputs; each outlet live
and receiving a gradient; refusals; CLI; monitor; a transplanted run trains 2 updates (outlets move) and resumes; a
pre-v3 spec passes unchanged; three flag combinations run forward. On a branch without the C# encoders the v3 buffers
of the sampled decisions are synthetic values that follow the buffer contract (the test prints which source it used).

## What is an estimate, what is not known

- Forecast damage is at the current modifiers: Strength an enemy gains before that move is not included (an
  underestimate; the Buff intent shows it is coming).
- combat_x ignores block gained at the end of the turn, the player's damage modifiers, other enemies' debuffs before a
  hit, attacks absorbed by a pet (WUPPY), attackers killed mid-hit by THORNS and draw / energy at the next turn start.
  The player's REGEN heal and EXTRA_TURN_POWER (no enemy turn) are modelled (added at integration).
- The derived budget is a greedy prefix over the hand within this turn's energy; damage per enemy and block are budgeted
  independently.
- Whether these inputs improve play is unmeasured: no ablation or probe has been run.

## Integration record (model/inputs-v3, 2026-11-15)

Merged v3/forecast f67c910, v3/combatx 5784f75, v3/derived e3fef1a, v3/model 47f229a onto train/fool-arms 509d552
(one text conflict in sim/VEC.md, resolved region by region). Evidence (state log and numbers:
`<scratch>/night/v3/INTEG.md`):

- C# whole suite on the merge: 1,691 passed, 0 failed (raven), including PreV3Digest 0f0fa04f70d5c665, the buffers
  0-45 digest 6dd710ec1b22a91b, both PreFool digests, NoMoveIds, determinize view-unchanged, FunctionOfVisibleState,
  RealisedUnderReseed. Train suite 526 passed, 1 skipped, 1 timing bound (derived CPU time on a loaded box, bound
  raised to 100 ms); vec 136, eval 88 passed.
- Flag off: a 3-update CPU training from scratch gives the same 3 metrics rows (1,365 fields) and the same final
  weights hash (7d5adbaeb55020d4) on train/fool-arms and on this branch.
- The Fool A10 checkpoint u6600 of arm A (weights c07e78e840af6cc0) transplanted with `transplant-v3` (weights
  c9be5d844a494cfd, +34,560 parameters) is bit-identical (logits, value, aux heads) on 695 real Fool A10 decisions
  of 11 types, with the real buffers (81 enemy rows with a known forecast, 77 valid combat_x rows, 239 candidate rows
  with non-zero pair features); resumed with the run-2 stage-1 flags + `--inputs-v3` for 3 CPU updates: finite loss,
  the monitor lists v3_enemy / v3_global / v3_pair, all three get gradients and move off zero.
- Real play (16 greedy games of fool-a10-dev-s128 with that checkpoint): 1,181 known forecast steps checked against
  what the enemy then showed: 0 disagreements without a visible event in between (17 after an enemy death / reattach /
  stun, 2 stunned); damage differs only when a power changed in between (current-modifier rule). Known share of live
  enemy rows: boss fights 97.4 % (step 1) / 95.4 % (step 2), all fights 79.2 % / 73.6 %. combat_x end-of-turn HP:
  670 / 689 turns exact (attack-only 243 / 252); every miss lost less than predicted.
- Cost: vec env steps on the same Mac, skeleton vs this branch: Python VecEnv Fool A10 5,761 -> 5,661 steps/s
  (-1.7 %), C# bench CPU per env step 390 -> 404 us (+3.6 %). Forward time of the u6600 model, flag on vs off, same
  real batches of 256 (CPU, 4 threads): combat 0.99x, mixed 1.02x.

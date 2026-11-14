# Training monitoring (2026-11-14)

Branch `train/diag-metrics` (based on `model/inputs-v2`). Code: `sim/tools/train/sts2train/monitor.py` (wiring),
`diagnostics.py` (groups A-G), `alerts.py` (H), `wandb_sink.py` (I); hooks in `ppo.py` (search "monitor hook");
flags in `cli.py`; tests in `tests/test_monitor.py`.

## In plain words

The trainer already wrote about 100 numbers per update to `metrics.jsonl`. The last long run (k20-kick, 23 hours)
still surprised us three times:

1. **The averages hid the blind spots.** About 90 % of all decisions are combat decisions, so the overall entropy,
   KL and explained variance are in effect combat numbers. The policy was nearly blind on card rewards, map routes
   and rest sites, and nothing in the log said so.
2. **The student drifted after the teacher left.** The teacher KL was only logged while the teacher loss was on, so
   when the kick coefficient reached zero we lost sight of how far the student moved away from the teacher; it lost
   a tenth of its level before anyone reacted, and the alerting ran on a laptop that was asleep.
3. **The updates were too large, and nothing showed it.** The level only rose as the learning rate came down.

The next run adds new model inputs (inputs v2: reward choices, static card features, map routes, event numbers;
later the effect descriptors) through layers that start at exactly zero. The key question there is whether the
network starts *using* them.

What the new signals tell you, and which surprise each one would have caught:

| Group | Signal (field prefix) | What it tells you | Would have caught |
| --- | --- | --- | --- |
| A | `by_type.<type>.*` | The usual update statistics split by the kind of decision the player sees (combat, card reward, other rewards, map, rest, shop, event, other prompts): share of steps, entropy, KL, clip fraction, size of the advantages, how well the value predicts returns there, number of choices, how sure the policy is of what it picked. | 1: card-reward / map / rest entropy and explained variance next to combat's |
| B | `adv.*`, `ret.*` | Spread and tails of the advantages and returns before normalisation (mean, std, min, max, 5th / 95th percentile). A sudden jump in the tails means a few transitions are steering the update. | (reward-scale problems, shaping bugs) |
| C | `ref.*`, `by_type.<type>.ref_*` | How far the student is from a fixed reference policy (by default the kick teacher): KL(student ‖ reference), how often both pick the same action, value difference; overall and per decision type. Runs every N updates **whether or not** the teacher loss is on. | 2: the drift after the kick ended |
| D | `upd.*` | How much each update moved the weights relative to their size, overall and per module group (encoders, trunk, policy head, value head, aux heads, each zero-initialised input path), and the per-group gradient norm before clipping. | 3: updates too large for the learning rate |
| E | `inputs.<path>.*` | For every zero-initialised input path: its weight norm (every update), the size of what it adds relative to what it is added to, and the **ablation KL**: how much the policy changes when that path is switched off. Zero means the network ignores the input. | the inputs-v2 question |
| F | `plast.*` | Plasticity: share of dormant units per layer (activation below 0.025 × the layer mean) and the stable rank of the trunk features, on a fixed probe batch. A rising dormant share or a falling rank means the network is losing capacity to learn. | (slow loss of plasticity in long runs) |
| G | `sys.*` | Load, process memory, host memory available, disk free, GPU utilisation and temperature. | (memory / disk trouble, a throttled GPU) |
| H | `alerts.jsonl` | Rules checked **inside** the training process on every row, so they fire while nobody's laptop is awake: non-finite loss, KL too high, a decision type's entropy collapsing, throughput dropping, evaluation regression (with a paired per-seed test), reference KL rising after the kick, update size jumping, memory / disk nearly full. Optional command or W&B alert per firing. | 2 and 3, at night |
| I | Weights & Biases | Optional mirror of all the above (plus evaluation rows and a per-game table per evaluation) to W&B, for browsing and phone alerts. Off by default; local files are always complete without it. | — |

Everything lands in `metrics.jsonl` (one row per update, as before) with or without any external service. The
monitor is **read-only**: with every group off the trainer runs the old code path, and with groups on the updates
are still bit-identical (test `test_read_only_bit_identical`: same final weights hash and the same PPO statistics
with the monitor absent, all-off and all-on).

## Decision types (group A)

Each decision gets exactly one type from its observation (`global_i.decision_kind`, `is_combat`, `prompt_kind`),
the legal rows (`cand.kind`) and, in combat, the kind of the action taken:

| decision_kind | condition | type |
| --- | --- | --- |
| Combat | chose PlayCard | `combat_play` |
| Combat | chose EndTurn | `combat_end` |
| Combat | chose UsePotion / DiscardPotion | `combat_potion` |
| Prompt | in combat (hand select / upgrade / pile pick) | `combat_prompt` |
| Prompt | prompt kind CardReward, out of combat | `card_reward` |
| Prompt | any other prompt out of combat (deck upgrade / remove / transform ...) | `prompt` |
| CardReward | the opened card screen | `card_reward` |
| Rewards | a TakeRewardCard / TakeRewardAlternative row is legal (macros) | `card_reward` |
| Rewards | otherwise (gold, potion, relic, proceed) | `reward_other` |
| Treasure | | `reward_other` |
| Map / RestSite / Shop / Event | | `map` / `rest` / `shop` / `event` |
| anything else | | `other` |

`combat` = combat_play + combat_end + combat_potion (every Combat decision). The three combat splits go by the
action taken, so their entropy / KL describe "states where the policy played a card", not a state-level split
(every combat state offers both).

## Field reference

All fields are added to the metrics row of the update; a field is absent when its group is off or was not due.

**A, free part (every update):** `by_type.<t>.n`, `.share` (of the update's valid decisions), `.adv_abs_mean`,
`.adv_abs_std` (|GAE advantage| before normalisation), `.ev` (explained variance of the stored value vs the return
over those decisions), `.cand_n` (mean legal rows), `.p_old` (mean probability of the chosen action under the
rollout policy = exp of the stored log-probability).

**A, probe part (every `--diag-probe-every` updates, default 10):** a sample stratified over the types (default
1,024 decisions, each type gets an equal share, rare types all their decisions) is run through the policy *after*
the update: `by_type.<t>.entropy`, `.approx_kl` (k3 estimator of the chosen action's log-ratio new / rollout,
clamped like the PPO loss), `.clipfrac` (|ratio − 1| > clip), `.p_new` (probability of the chosen action after the
update), `.probe_n`. Overall: `probe.entropy`, `probe.approx_kl`, `probe.clipfrac`, `probe.p_new`, `probe.n`, the
share-weighted mean over the types (so the stratification does not over-weight rare types). Note: `probe.approx_kl`
is the KL between the rollout policy and the policy *after all epochs*; the existing `approx_kl` is the mean over the
minibatches during the update.

**B:** `adv.mean`, `adv.std`, `adv.min`, `adv.max`, `adv.p05`, `adv.p95`; the same for `ret.*` (GAE returns).

**C (every `--ref-every` updates, default 10; sample `--ref-states`, default 4,096):** `ref.kl` = KL(student ‖
reference) over the legal rows, `ref.agree` (share of argmax agreement), `ref.v_absdiff`, `ref.v_diff` (student −
reference value), `ref.n`; per type `by_type.<t>.ref_kl`, `.ref_agree`, `.ref_v_absdiff`, `.ref_v_diff`. Reference:
`--ref-checkpoint`, default the run's `--teacher` (shared with the kick when the kick is on, loaded by the monitor when
the kick is off, e.g. a resume with `--kick-coef 0`). The reference must pass the same checks as a teacher (model
inputs, max_rows, macros); its input buffers join the rollout store.

**D (every update):** `upd.ratio` = ‖θ_after − θ_before‖ / ‖θ_before‖, `upd.delta_norm`, `upd.param_norm`; per group
`upd.<g>.ratio`, `.delta_norm`, `.param_norm`, `.grad_norm` (root-mean-square over the update's minibatches of the
group's gradient norm, measured before the global clip). Groups: `encoders` (embeddings and table encoders),
`trunk` (transformer blocks / state MLP), `policy` (candidate scorer `c_*`, `q_state`), `value`, `aux`, one
`in.<outlet>` per zero-initialised input path, `in.v2_inner` (the other v2 encoder layers). A zero-initialised path
has `ratio` null until its weights are non-zero (its `delta_norm` is the signal).

**E:** every update `inputs.<o>.w_norm`; every `--diag-every` updates (default 50) on the probe sample:
`inputs.<o>.out_ratio` (mean row norm of the path's output over rows whose input is non-zero / mean row norm of the
tensor it is added to), `.active_frac`, `.ablate_kl` (share-weighted mean over the types of KL(policy ‖ policy with
the path zeroed), on `--diag-ablate-states` = 512 stratified decisions), `.ablate_kl_top` / `.ablate_kl_top_type`
(the type where switching it off matters most), `.ablate_dv` (mean |value change|). Paths: `V2_OUTLETS` of an
inputs-v2 model, names a model lists in `zero_outlets` (for the effect path: add the outlet names there), and any
top-level Linear whose weight is all zero at start. Bases: `v2_route` → node encoder pre-activation,
`v2_event` → event encoder pre-activation, `v2_shop_card` → shop encoder pre-activation, `v2_route_cur` → map
token, `v2_static` → the card embedding table; proxies (the real summand is not a module output): `v2_rc_pool` vs
the global table token, `v2_rc_cand` / `v2_deck_cand` vs the state's term `c_state(state)` of the candidate
pre-activation. The ablation KL is the decisive number; the ratios are for scale.

**F (`--diag-plasticity`, on by default, every `--diag-every` updates):** `plast.dormant.<layer>` for `global_mlp.l1/l2`, `c_l2`
(legal candidate rows only), the ReLUs of `state_mlp`, `value_head` and the aux heads, and `blocks.<i>.ff1` (GELU);
`plast.dormant_frac` (unit-weighted); `plast.srank` / `plast.srank_frac` (stable rank, δ = 0.01, of the trunk
features `state_mlp` output). The probe batch (1,024 stratified decisions) is drawn at the first monitored update
and saved as `<run>/diag_probe.pt`, so a resume uses the same batch.

**G:** `sys.load1`, `sys.disk_free_gb`, `sys.disk_free_frac`, `sys.rss_mb`, `sys.mem_avail_gb`,
`sys.mem_avail_frac`, `sys.gpu_util`, `sys.gpu_temp_c`. Linux / psutil: every update; macOS without psutil: RSS and
memory from `ps` / `vm_stat` every 10 updates; GPU: `torch.cuda.utilization` / `temperature` (need pynvml), else
`nvidia-smi` every 10 updates. A reading that fails is left out; it never fails the run.

**Always:** `t_diag_s` (seconds the monitor spent after the update; not part of `t_total_s`), `diag_error` (only when
a diagnostic raised: the monitor logs once and carries on). Files: `monitor.json` (the monitor's config, the
reference, the outlets found), `alerts.jsonl`, `diag_probe.pt`, `wandb_run_id` (W&B only).

## Flags

| flag | default | |
| --- | --- | --- |
| `--diag-off` / `--diag-all` | | every group off / every diagnostics group A-G on |
| `--[no-]diag-by-type` | on | A |
| `--diag-probe-every N`, `--diag-probe-states S` | 10, 1024 | A's forward part (0 = never) |
| `--[no-]diag-adv` | on | B |
| `--[no-]diag-ref`, `--ref-checkpoint CKPT`, `--ref-every N`, `--ref-states S` | on with a teacher, 10, 4096 | C |
| `--[no-]diag-update` | on | D |
| `--[no-]diag-inputs`, `--diag-every N`, `--diag-ablate-states S` | on, 50, 512 | E (and F's period) |
| `--[no-]diag-plasticity`, `--diag-plast-states S` | on, 1024 | F |
| `--[no-]diag-sys` | on | G |
| `--[no-]alerts`, `--alert-rules JSON`, `--alert-cmd CMD`, `--alert-stop-on-nan`, `--alert-baseline-eval DIR` | on | H |
| `--[no-]wandb`, `--wandb-project`, `--wandb-entity`, `--wandb-name`, `--wandb-group`, `--wandb-mode` | off | I |

The monitoring flags are per session: they are not part of the TrainConfig, not in the checkpoint and not compared
on resume. `ppo.train(..., monitor=None)` (every caller other than the CLI, e.g. the tests) runs no monitor code;
the CLI passes `MonitorConfig()` with the defaults above.

## Alert rules (group H)

Defaults (`alerts.DEFAULT_RULES`):

| rule | type | fires when |
| --- | --- | --- |
| `loss_not_finite` | nonfinite | loss / policy_loss / value_loss / entropy / grad_norm / approx_kl is NaN or inf (also reported just before the trainer's existing stop at a non-finite PPO loss) |
| `approx_kl_high` | above | approx_kl > 0.05 on 5 consecutive updates |
| `entropy_floor` | type_below | a decision type's probe entropy < 0.02 on 5 consecutive probe measurements (50 updates at the default period) (only with ≥ 32 probe decisions) |
| `sps_drop` | below_median | env_steps_per_s < 0.5 × the session median (after 20 rows) on 5 consecutive updates |
| `update_size_jump` | above_median | upd.ratio > 3 × the session median (after 20 rows) on 5 consecutive updates |
| `eval_regression` | eval_regression | an eval series' progress_mean is below its best by more than 0.03 on 2 evaluations in a row **and** the paired per-seed difference against the pinned baseline (`--alert-baseline-eval DIR`, else the series' first evaluation) has a 95 % t interval entirely below 0 (≥ 8 games) |
| `ref_kl_high` | above | ref.kl > 0.5 on 3 consecutive reference measurements while kick_coef is 0 (or absent) |
| `host_memory_low` | below | sys.mem_avail_frac < 0.05 |
| `disk_low` | below | sys.disk_free_gb < 5 |

The thresholds of approx_kl_high, entropy_floor and ref_kl_high are first guesses, not calibrated on a real run;
adjust them after the first night. Each firing writes one row to `alerts.jsonl` (`rule`, `key`, `update`, `time`,
`message`, `values`), is rate-limited per (rule, key) to once per `cooldown_s` (1,800 s) of wall time (the
non-finite rule is never rate-limited), and goes to the notifiers. No rule stops the run, except `loss_not_finite`
with `--alert-stop-on-nan` (raises after writing the row). The trainer's own stop at a non-finite PPO loss is older
behaviour and unchanged.

Overrides: `--alert-rules` takes a JSON file or inline JSON, a list of rule objects or
`{"cooldown_s": S, "rules": [...]}`. Same name = override keys; `"enabled": false` = off; a new name = a new rule
(types: `nonfinite`, `above`, `below`, `above_median`, `below_median`, `type_below`, `eval_regression`; parameters
in the `alerts.py` docstring). Example:

```json
{"cooldown_s": 3600, "rules": [
  {"name": "approx_kl_high", "threshold": 0.03, "for": 10},
  {"name": "card_reward_unused", "type": "below", "field": "by_type.card_reward.entropy", "threshold": 0.05, "for": 20},
  {"name": "disk_low", "enabled": false}]}
```

`--alert-cmd` example (a phone push via a webhook; the command gets the alert row as JSON on stdin, runs in a
background thread with a 30 s timeout, and its failure is only logged):
`--alert-cmd "sh -c 'curl -s -X POST -H Content-Type:application/json --data-binary @- \"$ALERT_WEBHOOK\"'"`
(the webhook URL comes from the environment, not from a file in the repo).

## Weights & Biases (group I)

The sink uses the standard `wandb` Python client (W&B now runs on CoreWeave's platform; nothing here uses a
platform-specific API). It uploads: every metrics row (sections by field prefix: `by_type/`, `upd/`, `ref/`,
`inputs/`, `plast/`, `sys/`, `adv/`, `ret/`, `probe/`; the plain fields under `train/`), every evaluation row
(`eval/<seedset>/<mode>/...`), the run config and the monitor config, each alert (`wandb.alert`, level WARN), and per
evaluation a table `eval_games/<seedset>/<mode>` with one row per game: seed, key, character, progress, result, act,
floor, killer, deck size, relic count, HP on entering the last boss fight (and as a fraction of max HP). Nothing
else: no checkpoints, trajectories or source (`save_code=False`, no artifacts). All rows use the trainer's `update`
as the x axis, so a resume that re-does updates logs cleanly. The W&B run id is stored in `<run>/wandb_run_id`, and a
resume continues the same W&B run.

The key: our code never reads, writes or logs it. W&B reads it from the environment variable `WANDB_API_KEY` or its
own login state. Without the package or a working login the trainer logs one line and continues with local files.

Colab setup:

1. In Colab, open the key icon (Secrets) in the left bar, add a secret named `WANDB_API_KEY` with the key from
   https://wandb.ai/authorize, and enable notebook access for it.
2. In the notebook, before starting training:
   ```python
   !pip -q install wandb
   import os
   from google.colab import userdata
   os.environ["WANDB_API_KEY"] = userdata.get("WANDB_API_KEY")   # never print it
   ```
3. Start training with `--wandb --wandb-project sts2-silent-a10 --wandb-name <line id>` (add `--wandb-entity <team>`
   for a team project). For phone alerts, turn on Slack or e-mail notifications for "run alerts" in the W&B user
   settings.
4. If the runtime has no network or no key, the run still trains and logs locally; `--wandb-mode offline` writes the
   W&B files under `<run>/wandb/` for a later `wandb sync`.

## Cost (task J)

Setup: CPU, 4 threads, Silent A10, inputs-v2 smoke-size model (aux heads, deck counts), 32 envs x 64 steps = 2,048
decisions per update, minibatch 512, 4 epochs: about 5 s per update, almost all of it the PPO update. The Mac was
shared with other jobs, so the update time itself varied by up to 2x between runs with identical work; the costs
below are therefore the monitor's own measured time (`t_diag_s`, plus the group-D gradient probe timed inside the
update) divided by the same run's `t_total_s`, not differences of update times. Every run produced the same final
weights hash as the run without the monitor (read-only check at this scale too).

Per group, measured alone (12 updates, the first 2 dropped; periodic parts forced to every update and then divided
by their default period):

| group | cost per measurement | default period | cost at the default |
| --- | --- | --- | --- |
| A free part (shares, \|adv\|, ev, cand_n, p_old) | 1.6 ms | every update | 0.02 % |
| A probe (forward of the stratified sample, 2,048 states measured) | 0.41 s (8.4 % of an update) | 10 updates, 1,024 states | ~0.4 % |
| B advantage / return stats | 0.35 ms | every update | < 0.01 % |
| C reference (forward of 4,096 states with student and reference) | 0.91 s (17 %) | 10 updates | ~1.7 % (only with a teacher / --ref-checkpoint) |
| D update size (snapshot + norms 4.6 ms, gradient probe 8.7 ms) | 13 ms | every update | 0.27 % |
| E weight norms | 0.8 ms | every update | 0.02 % |
| E ratios + ablation (9 outlets, 1,024 states measured) | 1.2 s (41 %) | 50 updates, 512 states | ~0.5 % |
| F plasticity (1,024-state fixed batch) | 0.13 s (4.9 %) | 50 updates | ~0.1 % |
| G system (macOS without psutil: `ps` / `vm_stat` every 10 updates, ~0.11 s) | 10 ms average | every update | 0.37 % |
| H alerts | < 0.1 ms | every update | 0 % |

The default set, measured together over 52 updates (50 counted): `t_diag_s` 6.28 s + gradient probe 0.54 s out of
478.7 s of update time = **1.42 %** (1.31 % without the gradient probe), under the 2 % budget. It is not spread
evenly: the updates with a probe (every 10th) take 0.33-0.55 s more, the update after a probe on macOS 0.1 s more
(the slow system sample), and every 50th update about 3.7 s more (probe + ablations + plasticity). With a
reference policy (`default_plus_ref`, ref every 10) the same run measured 2.37 %; that is the price of group C on a
CPU run, on top of a kick that already runs the teacher on every minibatch.

The first defaults (probe every update, E every 10 with 1,024 ablation states) measured 13.7 % on this run and were
cut to the values above. On a GPU run with a 19.7 M model and ~100k decisions per update the forward passes of the
monitor are a much smaller share of the update (an update runs epochs x batch forward + backward passes, the probe
1,024-4,096 no-grad forwards), so `--diag-probe-every 1 --diag-every 10` should be affordable there; this was not
measured (no GPU used). Raw numbers: `scratchpad/night/diag/cost-groups.json` (groups) and
`scratchpad/night/diag/costrun3/cost.json` (default set), script `scratchpad/night/diag/cost.py`.


## What to look at first in the next run (inputs v2)

1. `inputs.<o>.ablate_kl` and `upd.in.<o>.delta_norm` per path: zero means the network does not use the new input
   yet. `inputs.v2_rc_pool` / `v2_rc_cand` should come up on `card_reward` (`ablate_kl_top_type`), `v2_route*` on
   `map`, `v2_event` on `event`, `v2_deck_cand` on `rest` / `shop`.
2. `by_type.card_reward.entropy`, `.ev`, `.p_old` vs `by_type.combat.*`: whether the non-combat decisions get
   sharper and better predicted as the new inputs come in.
3. `ref.kl` and `by_type.<t>.ref_kl` across the end of the kick: a steady rise after kick_coef reaches 0 is the
   k20 drift; the alert fires at 0.5.
4. `upd.ratio` and `upd.<g>.ratio` against the learning-rate schedule.

## Dashboard

`scripts/dashboard/dash_data.py` now also writes `diag.json` (per line and update, thinned like `metrics.json`:
probe entropy / KL, ref KL / agreement, update ratios overall and for policy / value / trunk / encoders, advantage
std / p95, dormant fraction, srank, memory, GPU util, t_diag_s, and per type (combat, card_reward, reward_other, map,
rest, shop, event, prompt, combat_prompt) share / entropy / approx_kl / p_new / ev / ref_kl, and the largest input
ablation KL) and `alerts.json` (one row per alert), only when a run has those fields, so the v2 dataset contract is
unchanged. Not done: the page (`index.html`) and the claude.ai dataset documents do not show them yet. To add:
a "per decision type" panel (entropy and explained variance by type, lines per type), a "reference drift" chart
(ref_kl with the kick coefficient on a second axis), an "update size" chart (upd_ratio per group, log scale), an
"inputs used" chart (inputs_ablate_kl_max), and an alerts table; plus two new dataset documents (`diag`, `alerts`)
in the refresh procedure.

## Not verified

- The real `wandb` package: it is not in the local uv cache and was not downloaded; the sink was tested against a
  fake module with the same calls (`init`, `log`, `define_metric`, `Table`, `alert`, `finish`). The first real use
  should be a short `--wandb --wandb-mode offline` run.
- CUDA: GPU utilisation / temperature, bf16 autocast in the probe forwards, and the cost on a GPU-sized model and
  batch were not run (CPU only).
- The alert thresholds are not calibrated against a real long run.
- Group A on `--overlap double` runs (the store is shared, so it should work, but no test runs it).

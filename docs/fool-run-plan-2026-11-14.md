# First Fool training run on a rented Colab GPU: plan (prepared, NOT launched) — 2026-11-14

Branch `train/fool-run-prep` (from the trunk `integ/v0113-fool` c6c7e0d; not pushed). Scripts: `scripts/colab/fool/`
(list in its README). Nothing here has started a runtime, uploaded a file, sent an e-mail or called a cloud API; the
user has not approved the run or the spend.

## In plain words

**What it is.** One unattended run on one rented Colab A100: the Silent model from the last run (k20, update 4440),
converted so it can read the new inputs (model inputs v2, effect descriptors, the Fool's own inputs), learns to play
the Fool at Ascension 0 on game version v0.113.0. No teacher. The laptop is needed only for the first ten minutes
(create the machine, copy the files, press start); after that everything happens on the rented machine, and the
results land in the cloud storage bucket.

**Budget assumption.** 60 compute units (I did not ask; this is the size the task gave). The last run used about
6.7 units per hour of A100, so 60 units buy 8.95 hours from the moment the machine is created. Every deadline below
is computed from that moment.

**What happens, in order:**

| clock (from creation) | stage | what happens | units (about) |
| --- | --- | --- | --- |
| 0:00 – 0:12 | setup (laptop) | create the A100 machine, register it with the keep-alive pinger, copy the bundle (about 6 MB with the simulator library) and fetch the Silent model (236 MB) from the bucket, check its fingerprint, start | 1.3 |
| 0:12 – about 0:50 | **stage 0: GPU smoke** | convert the model (three conversions); check it loads on the GPU; evaluate the unconverted-behaviour start on both Fool test sets (the baseline every later number is compared with); two short training sessions (6 + 3 updates, the second resumed from the first) with every new path switched on; an automatic pass / fail verdict. **If anything fails, the run stops here by itself.** | 4 |
| about 0:50 – 8:12 | **stage 1: training** | 30 warm-up updates at a very low learning rate, then three phases at falling learning rates (5e-5 for 55 % of the time, 2.5e-5 for 25 %, 1.25e-5 for 20 %); a quick test on the 128 Fool A0 games every 100 updates, on the 128 Fool A10 games every 300 updates; the stop rules are checked every minute | 49 |
| 8:12 – 8:42 | **stage 2: final tests** | the newest model (no picking) plays both 128-game sets; each game is compared with the same game played by the starting model; a summary in Chinese is written and everything is copied to the bucket | 3.4 |
| 8:42 – about 8:50 | stop | the run's last log line makes the keep-alive pinger switch the machine off (it checks every 5 minutes) | 1 |

Expected total: about 59 of the 60 units. If the speed of the last run holds (16.5–17.2 seconds per update; the Fool's
speed was never measured on a GPU), stage 1 gives about 1,500 updates: 30 warm-up, about 850 at 5e-5, 390 at 2.5e-5
and 310 at 1.25e-5.

**When it stops by itself:**
- stage 0 fails any check (about 0:50, about 5–6 units spent);
- the trained model is clearly worse than the starting model on either Fool test set, twice in a row;
- the loss becomes not-a-number twice (the first time the run steps down to the next, lower learning rate);
- training speed collapses to under 40 % of its normal level twice (the first time the session is restarted);
- the training deadline (8:12) is reached, and at 8:42 everything ends no matter what; a separate dead-man timer kills
  the run at 8:47 should it hang, so its last line always appears and the machine is always switched off.
- A softer rule: when the A0 test score falls clearly below the best score so far twice in a row, the learning rate
  steps down early (the lesson of the last run: the level only held and rose at lower rates); in the last phase this
  ends training.

**What the user receives** (all in the bucket under `runs/fool-a0-01/`):
- `final/summary.md`: the result in plain Chinese — final against start on both Fool sets with 95 % intervals, wins,
  Act 1 boss record, the learning-rate phases, why training stopped, the alerts, how much the network uses the Fool
  inputs, and what is not verified; `final/summary.json` holds the same numbers; `final/DONE` marks the end
  (`final/ABORTED` if the run ended abnormally).
- While it runs: `fool-status.txt` (rewritten every 5 minutes by the machine itself: update, phase, units spent, last
  test scores against the start), `alerts/<time>-<rule>-u<update>.json` (one file per alert, written by the training
  process itself within seconds), `guard.jsonl` (every automatic stop / step-down decision), and the usual training
  files.
- **No e-mail is set up.** The k20 run's result e-mail came from a cloud routine reading signed links; setting one up
  again (or sending the summary by hand) needs the user's go.

## Stage 0 in detail: what must pass before anything else spends time

Run by `fool_chain.sh` on the machine; verdict by `fool_smoke_check.py` (`RUN/stage0.json`, `RUN/STAGE0_PASS` or
`STAGE0_FAIL`). These are exactly the paths that never ran on a GPU:

| check | passes when |
| --- | --- |
| conversion | `transplant-inputs` → `transplant-effects` → `transplant-fool` of the k20 student on the machine (fingerprint of the student checked at staging: sha256 834b2a3e…) |
| `cuda_load` | `fool_cuda_check.py`: the converted checkpoint loads on CUDA against the bundle's library (spec check), all three input sets in its architecture, every tensor on the GPU, the effect-descriptor residual cache hits on the second call and is bit-equal to a fresh computation on the GPU, and `train()` clears it. (A different weights fingerprint than the Mac's 9b8f84e976acea9a is only a warning: the conversion draws inner weights from torch's CPU generator.) |
| `baseline_a0`, `baseline_a10` | the start plays the 128 games of each Fool set on the GPU with a mean within 0.03 of the CPU reference (0.3660 / 0.2618): the converted model behaves the same on CUDA |
| `config` | the smoke ran on CUDA with bf16 mixed precision and the compiled update, Fool, A0, all three input sets |
| `updates`, `finite`, `compile_check` | updates 4441–4449 all logged; losses finite; the trainer's own compiled-vs-eager checks present and none says MISMATCH |
| `monitor` | `inputs.fool_*` ablation fields, `upd.in.fool_*`, per-decision-type fields, system fields in the rows (GPU utilisation: warning only) |
| `eval_a0`, `eval_a10` | in-training evaluations without error: fool-a0 every 3 updates, the fixed-endpoint one on fool-a10 at 4446 with its pinned checkpoint |
| `alert` | a probe alert fired inside the trainer and `fool_alert_push.py` uploaded it to the bucket |
| `resume` | the second session started at update 4447 from the first session's checkpoint |
| `throughput` | seconds per update measured; the projected number of updates before the training deadline is at least 300 |

## Stage 1: the learning-rate schedule and why

**Choice:** warm-up 30 updates at 1e-5, then 5e-5 (55 % of the training time), 2.5e-5 (25 %), 1.25e-5 (20 %). Same
batch as k20 (2,048 games × 64 steps per update, minibatch 4,096, one epoch), entropy coefficient 0.005, reward recipe
of the student's own training. All of it is passed explicitly in every session, because a resumed checkpoint brings
k20's last configuration (one real CPU update with this exact flag list confirmed that every inherited value —
learning rate, game count, rollout, minibatch, test sets, loop breaker, `--no-best`, character, ascension — is
overridden; the seed-stream prefix K20 is kept on purpose: changing it on a resume was not tried).

**Why:**
- k20's lesson: with plain PPO the 19.7 M model slid at 3e-4 (per-update KL about 0.006–0.009), held at first and then
  slid slowly at 1e-4 (stage thirds 0.482 / 0.475 / 0.468), and its level rose only at 5e-5 and below (stage means
  0.486 at 5e-5, 0.496 at 2.5e-5, 0.503 at 1.25e-5). So no rate above 5e-5.
- But this run is not polishing a level, it must change the policy for a new character (the start is at 0.366 on Fool
  A0 against 0.54 for the same model on the Silent) and bring four zero-initialised Fool input layers to life. Starting
  at 1.25e-5 would probably move too little in 8 hours. 5e-5 is the highest rate that was seen to improve, so it gets
  the longest phase; the decay that most likely produced k20's +0.02 follows.
- The warm-up: the conversion gives the new layers fresh optimizer moments, and Adam's first steps on fresh moments are
  full-size whatever the gradient; 30 updates at 1e-5 (about 9 minutes) let the moments settle.

**What the operator watches (only if someone is awake; the run does not need it):**
- Raise to 1e-4 if, about 300 updates into the 5e-5 phase, `approx_kl` stays under 0.001, the A0 test is flat against
  the start (paired interval containing 0), and `inputs.fool_*.ablate_kl` is still under about 1e-4 (the network
  ignores the Fool inputs): the policy is not moving.
- Lower early if `approx_kl` stays above about 0.01 (k20's sliding regime) or the sampled training progress falls over
  200 updates; the guard already steps down by itself on a clear A0 drop.
- How: stop launcher and chain together with SIGKILL (no ": done" line, so the machine stays on), edit
  `/content/sts2/line.env` (`LR_PLAN`), restart with `bash /content/sts2/start_line.sh fool_go.sh <log>`: finished
  phases are skipped (`RUN/phases_done.txt`), the phase in progress restarts with the new rate from the last
  checkpoint, the time windows keep their anchor (`RUN/main_start.txt`).

## Stage 2: final evaluation

The newest checkpoint (by update number, no selection) plays `fool-a0-dev-s128` and `fool-a10-dev-s128` greedily,
loop breaker off, all macros, on the same machine, bundle and device as the baseline; each game is paired with the
start's game on the same seed: mean difference with a 95 % t interval, better / worse / same counts, wins with Wilson
intervals, Act 1 boss funnel. `sts2train compare` writes the same comparison (`evals/final/compare-{a0,a10}.txt`).
`best.pt` (chosen on fool-a0 itself) is also played on fool-a0 when time allows, and is reported as selected, never as
the headline. The A0 set steered the run (step-downs, the stop rule, `best.pt`), so its final number is not a clean
held-out result; the A10 set only feeds the regression stop rule.

## Stop rules (exact)

| rule | condition | action | where |
| --- | --- | --- | --- |
| budget | now ≥ hard end = creation + 60 / 6.7 h − 15 min | end at once (the final stage had its own window before) | `fool_guard.py`, chain, dead-man in `fool_go.sh` (+5 min) |
| deadline | now ≥ training deadline = hard end − 30 min | stop training, final stage | guard, `--max-hours` of every session |
| non-finite loss | an `loss_not_finite` alert (the trainer runs with `--alert-stop-on-nan`) or a non-finite loss / KL / gradient norm in a row | first time: next, lower learning rate from the last checkpoint; second time (or in the last phase): stop | guard |
| regression against the start | the last two A0 tests (or the last two A10 tests), both at least 150 updates after the start, each paired against the start on the same 128 seeds with a 95 % interval entirely below 0 and a mean drop of at least 0.01 | stop training, final stage | guard |
| throughput collapse | median environment steps/s of the last 10 rows of a session < 40 % of the reference (median of rows 15–45 of the first long session) | first time: restart the session; second: stop | guard |
| stall | `metrics.jsonl` not growing for 45 min (60 min before a session's first row) | counts as a trainer failure; 3 failures in a row stop training; compile switched off after a compile-looking failure | chain watchdog |
| drop from the best | inside the current phase, the last two A0 tests each more than 0.03 below the best test so far and each significantly below it paired on the same seeds | next, lower learning rate (once per phase); in the last phase: stop | guard |

The thresholds are first choices, not calibrated on Fool noise. The "drop from the best" rule compares with a
maximum over noisy tests, which is biased upward by about one or two standard errors (one 128-game test has a standard
error of about 0.012), so it can fire on noise, roughly once per phase at a guess; its action (a lower rate) is the
one k20 showed to be safe. In-process trainer alerts (non-finite loss, KL above 0.02 for 5 updates, a decision type's
entropy collapsing, speed drop, update-size jump, memory / disk low, the trainer's own evaluation-regression rule) are
written and pushed to the bucket but do not stop anything by themselves, except the non-finite one.

## Commands

Prerequisites (each needs the user's go; none was done here):
1. The linux-x64 simulator library for this commit. Its cache key is `aa0929959230` (the simulator trees are those of
   the trunk). No cached copy exists on this Mac; building it uses the team server's Docker over ssh:
   `scripts/train/make_colab_bundle.sh --aot-only` (writes `tmp/colab/aot/aa0929959230/Sts2Sim.Vec.so`).
2. The bundle, from a commit of this branch (it carries the fix that ships the effect tables):
   `AOT_SO=tmp/colab/aot/aa0929959230/Sts2Sim.Vec.so scripts/colab/fool/fool_bundle.sh` →
   `tmp/colab/sts2fool-<sha>.tar.gz` (its manifest must say `"aot_present": true`).
3. The Tokyo keep-alive loop must be running (`~/sts2keep/RUN`, a `colab_keepalive` process); `fool_provision.sh`
   checks it before stage and start.

Launch (Mac; every subcommand also has `--dry-run`, which prints the cloud commands without running them):

```bash
P=scripts/colab/fool/fool_provision.sh
$P new sts2f1                                   # budget clock starts here (creation time -> ~/.config/sts2train/fool/sts2f1.state)
$P keepalive sts2f1                             # immediately: the pinger keeps the GPU and stops it on ": done"
$P stage sts2f1 tmp/colab/sts2fool-<sha>.tar.gz # bundle + key + line.env; student fetched from the bucket, sha256 checked
$P start sts2f1                                 # fool_go.sh -> fool_chain.sh: stage 0, 1, 2 without the Mac
$P status sts2f1                                # any time (one ssh); or, without touching the machine:
scripts/colab/fool/fool_fetch.sh status         # fool-status.txt + guard.jsonl from the bucket
scripts/colab/fool/fool_fetch.sh results        # after final/DONE: summary.md etc. to tmp/fool-a0-01/final/
```

Knobs (environment of `stage`, written to `line.env`): `BUDGET_UNITS` (60), `UNITS_PER_HOUR` (6.7), `LR_PLAN`
("5e-5:0.55 2.5e-5:0.25 1.25e-5:0.20"), `WARM_U` (30), `WARM_LR` (1e-5), `EVAL_EVERY` (100), `EVAL_AT_EVERY` (300),
`RUN_NAME` (fool-a0-01), `EXTRA` (extra trainer flags, appended last). Inspect the whole plan without any machine:
`SPEC=<a line.env> bash scripts/colab/fool/fool_go.sh --dry-run`.

The trainer command the chain runs in stage 1 (one session; `run_train.sh` adds `--out RUN --resume auto --threads 12
--envs 2048`):

```
--characters FOOL --ascension 0 --inputs-v2 --inputs-effects --inputs-fool --rollout 64 --minibatch 4096 --epochs 1
--device cuda --amp --compile default --kick-coef 0 --kick-value-coef 0 --teacher none --start-mode stream
--start-saves none --harvest off --macros all --overlap off --objective protocol --win-bonus 1.0 --acq-shaping
--acq-deck-coef 0.003 --acq-relic-coef 0.01 --acq-upgrade-coef 0.012 --boss-hp-bonus 0.1 --boss-hp-min-act 2
--cycle-cost 0.01 --gamma 1.0 --lam 0.99 --clip 0.2 --vf-coef 0.5 --ent-coef 0.005 --max-grad-norm 0.5 --step-cap 3000
--floor-step-cap 80 --loop-breaker off --eval-threads 12 --eval-at '' --best --ckpt-every 50 --ckpt-every-min 20
--keep-ckpts 6 --log-every 1 --diag-all --ref-checkpoint /content/sts2/start/s-fool-u4440.pt --alert-stop-on-nan
--eval-every 100 --eval-seedset fool-a0-dev-s128 --eval-at-every 300 --eval-at-seedset fool-a10-dev-s128
--eval-at-modes greedy-off --pin-every 100 --alert-rules <bundle>/fool/alert-rules.json
--alert-baseline-eval RUN/evals/baseline/a0
--alert-cmd "python3 <bundle>/fool/fool_alert_push.py --run RUN --key /content/sts2/gcs-sts2-ckpt.json --bucket <bucket>"
--lr <phase rate> --max-updates <4470 in the warm-up, else 0> --max-hours <window left>
```

## What was checked here (Mac, CPU, no network)

- Unit tests `tests/test_fool_py.py`: 23 passed (budget arithmetic, paired statistics, every guard rule and its
  order, alert push, status, stage-0 verdict pass and four failure kinds, Chinese report with and without data).
- Stub chain test `tests/test_fool_chain.sh`: 54 checks passed (normal run with re-run; stage-0 failure; regression
  stop; drop-from-best step-down then stop; non-finite twice; throughput restart then stop; deadline passed;
  no time for stage 0; hard end passed; dry-runs; the dead-man timer killing a hung chain).
- `--dry-run` of every script: `fool_bundle.sh`, `fool_provision.sh` (new, keepalive, stage, start, status; a `-noaot`
  bundle is refused at stage), `fool_go.sh` + `fool_chain.sh`, `fool_guard.py`, `fool_status.py`,
  `fool_alert_push.py`, `fool_smoke_check.py`, `fool_report.py`, `fool_cuda_check.py`, `fool_fetch.sh`. Nothing was
  written under `~/.config`, nothing left the machine.
- Real code, CPU: `fool_cuda_check.py --device cpu` on the converted student: every check passes, fingerprint
  9b8f84e976acea9a, cache hit and bit-equal. One real training update with the chain's exact stage-1 flag list (CPU
  sizes appended): runs, resumes from 4440, finite loss, every inherited k20 value overridden as listed above, the
  reference policy (monitor group C) loads. `fool_report.py` on the real CPU smoke data of the readiness work
  reproduces its numbers (paired +0.0409 [+0.0133, +0.0685], Act 1 boss 33 of 105 at the start).
- The bundle, built locally without the linux library (`--no-aot`, inspection only, not uploaded):
  `tmp/colab/sts2fool-2ef0081fce-noaot.tar.gz` (commit 2ef0081, the scripts as committed here), 813,728 bytes,
  51 files: `wheels/` sts2vec 63,542 B and sts2train 311,235 B; `seedsets/` 12 sets (80,224 B) including both Fool
  sets; `effects/v0.113.0/` 15 files (2,541,578 B unpacked; loaded through `STS2_EFFECTS_DIR` from an earlier build
  of the same bundle they equal the source tables row for row); `fool/` 18 files (the scripts of this folder, the
  README, `alert-rules.json`, plus `kick_upload.py`, `start_line.sh`, `gcs_sync.py`, `w3m_fetch.py`); at the top
  `run_train.sh`, `smoke_bundle.sh`, `requirements-colab.txt`, `manifest.json` (`"aot_present": false`). The real
  bundle adds `lib/Sts2Sim.Vec.so` (an older build of it was 13.5 MB; this one was not built).
- A bug found and fixed on the way: an installed `sts2train` wheel cannot find the effect-descriptor tables
  (`effects_dir()` points next to the source tree) and training with `--inputs-effects` loads them unconditionally,
  so the old bundle layout would have failed at the first session. The bundle now ships them and `run_train.sh` /
  the chain export `STS2_EFFECTS_DIR`.

## What stays unverified until stage 0 has run

- Everything on a GPU: loading the converted model on CUDA, the compiled and bf16 update with all three input sets,
  the residual cache on CUDA, GPU memory with the full monitor and the reference model, in-training evaluation on a
  Fool set (the fixed-endpoint `--eval-at` path on a Fool set has never run outside the stub), alert delivery to the
  bucket, resume on the GPU.
- The speed of Fool training on an A100 (all hour and update counts above use k20's Silent speed).
- The linux library for this commit (never built), and its GLIBC level against Colab's.
- That `runs/k20-kick/checkpoints/ckpt-0004440.pt` is in the bucket with the expected fingerprint (only the local copy
  was hashed).
- The real upload paths (`fool_alert_push.py`, status uploads, `kick_upload.py`, `gcs_sync.py`) under this chain; the
  `timeout` / `setsid` branches of the chain (the Mac has neither, so the stub test ran without them); the dead-man
  timer on Linux.
- Whether the Tokyo keep-alive loop is running today; the 6.7 units-per-hour rate; A100 availability.
- The stop-rule thresholds against real Fool noise; whether 5e-5 moves the policy enough (see the operator signals).
- Known model / simulator limits from the readiness document: arrow slots and Ascension above 1 not checked against
  the game, descriptor judgement by its author only.

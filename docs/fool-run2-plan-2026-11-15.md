# Fool run 2 at Ascension 10: plan (prepared, NOT launched) — 2026-11-15

Branch `train/fool-run-02` (from `train/fool-run-01` ca658ad; not pushed). Knobs: `scripts/colab/fool/run2.env`.
Nothing here created a runtime, uploaded a file or spent a unit. Launch needs the user's go.

## In plain words

**What it is.** One unattended run on one rented Colab A100, like run 1: the best model of run 1 (update 5700) keeps
training the Fool, now at **Ascension 10** (进阶 10). Same inputs (v2, effect descriptors, the Fool's own), same monitor,
same game version (v0.113.0), no teacher. The laptop is needed for about ten minutes at the start; then everything
runs on the rented machine and the results land in the bucket under `runs/fool-a10-02/`.

**How long, how many units.** 60 units, about 8.9 hours at 6.75 units per hour, counted from the moment the machine
is created. The balance should be about 110 units after run 1 (read it before the launch), so about 50 remain after
run 2.

| clock (from creation) | stage | what happens | units (about) |
| --- | --- | --- | --- |
| 0:00 – 0:12 | setup (laptop) | create the A100, register the keep-alive pinger, start the timed backstop on the Tokyo machine, copy the bundle, fetch run 1's u5700 checkpoint from the bucket and check its fingerprint, start | 1.3 |
| 0:12 – about 0:35 | **stage 0: short re-check** | the checkpoint loads on the GPU; it plays the 128 A10 and 128 A0 test games and must land within 0.03 of run 1's own numbers for it (0.4586 / 0.7549); one training update at A10 (the first compile takes about 11 minutes); one in-training evaluation on each set; automatic pass / fail. **A failure stops the run here (about 4 units).** | 2.6 |
| about 0:35 – 8:08 | **stage 1: training at A10** | 20 warm-up updates at 1.25e-5 (run 1's last rate), then 5e-5 for two thirds of the time and 2.5e-5 for the last third; the A10 test (128 games) every 100 updates, the A0 test every 300 updates; the stop rules every minute | 51 |
| 8:08 – 8:38 | **stage 2: final tests** | the newest model and the starting model each play the **new 512-game A10 set** (never used before, used only here), paired game by game; the newest model also plays both 128-game sets; a Chinese summary; upload; `final/DONE` | 3.4 |
| 8:38 – about 8:45 | stop | the last log line makes the keep-alive pinger switch the machine off; the Tokyo backstop stops it at 8:51 whatever happens | 1 |

If run 1's speed holds (186.7 updates per hour, 19.3 s per update including the evaluations), stage 1 gives about
1,400 updates (5700 → about 7100): 20 warm-up, about 930 at 5e-5, about 460 at 2.5e-5. A10 games end earlier than A0
games, so the speed may differ; it was not measured.

**When it stops by itself:**
- stage 0 fails any check;
- the model is clearly worse than the start on the A10 test (paired interval below 0 and at least 0.01 lower) twice
  in a row, or on the A0 test by at least 0.05 twice in a row (A0 is only watched for collapse; a small A0 loss while
  learning A10 is acceptable);
- the loss becomes not-a-number twice (the first time the rate steps to the next phase);
- speed collapses under 40 % of normal twice (the first time the session restarts);
- the training deadline (8:08) / hard end (8:38); the dead-man timer kills a hung chain at 8:43; the Tokyo backstop
  stops the machine at 8:51 (money end 8:53 minus 2 minutes).
- The learning rate goes down by plan, at a fixed time. The guard lowers it early only on clear evidence: the last two
  A10 tests, both in the current phase, are each below the best earlier A10 test with a paired 95 % interval entirely
  below zero (in the last phase this ends training).

**What the user receives** (bucket `runs/fool-a10-02/`): `final/summary.md` in plain Chinese with the headline =
start vs final on the 512-game A10 set (mean progress, paired difference with its 95 % interval, wins with Wilson
intervals), the 128-game A10 / A0 results against the start, the curve, the learning-rate phases, the alerts, the
input-use numbers; `final/summary.json`; `final/DONE` (or `final/ABORTED`). While it runs: `fool-status.txt` every 5
minutes, `alerts/`, `guard.jsonl`. No e-mail is set up.

## Why u5700

Run 1's checkpoints from u5200 on are a plateau: on the 128-game sets no two of them differ significantly
(paired, same seeds). Candidates evaluated on BOTH sets with the same weights:

| checkpoint | A10 dev (eval-at) | A0 dev | A0 wins | A10 games reaching Act 3 |
| --- | --- | --- | --- | --- |
| u5400 | 0.4463 | 0.7663 | 9 / 128 | 7 |
| **u5700** | **0.4586** | 0.7549 | 17 / 128 | 12 |
| u5800 (final) | 0.4438 | 0.7640 (in training 0.7666) | 19 / 128 | 13 |

Paired differences: A10 u5700 − u5400 +0.012 [−0.021, +0.045], u5800 − u5700 −0.015 [−0.048, +0.019]; A0 u5700 −
u5400 −0.012 [−0.050, +0.027], u5800 − u5400 +0.000 [−0.042, +0.042]. A0 wins did rise: u5800 vs u5400, 14 games won
only by u5800 against 4 only by u5400 (exact p 0.03); u5700 vs u5400 12 vs 4 (p 0.08); u5800 vs u5700 8 vs 6 (p
0.79). u5700 and u5800 are equally good on the evidence; u5700 has the highest A10 number (the target of run 2) and
the A0 win level of the late checkpoints, so it is the start. u5200 (the A0 peak, 0.7849) was never evaluated on A10
and won only 10 A0 games. Bucket: `runs/fool-a0-01/checkpoints/pinned-0005700.pt` (246,946,008 bytes, sha256
070cb028…).

## The orchestrator's design and where this plan deviates

1. **Start = run 1's best checkpoint, A10, same inputs and monitor.** Kept. The checkpoint is u5700 (argument in
   `run1-report.md` of the operator notes and below); no conversion: `START_MODE=checkpoint` copies it. The monitor's
   reference policy (group C) is the start itself.
2. **Learning rate 5e-5 after a short warm-up, decay by plan to 2.5e-5 in the last third.** Kept:
   `LR_PLAN="5e-5:0.67 2.5e-5:0.33"`, warm-up 20 updates at 1.25e-5 (run 1's last rate; the checkpoint's Adam moments
   are settled, so 20 rather than 30 updates; the reason for any warm-up is the jump to A10, whose returns and
   advantages are distributed differently and the value head starts off). Evidence for 5e-5: in run 1 the A0 test
   rose from 0.49 to 0.73 in the 430 updates at 5e-5 and was still rising (+0.060 paired [+0.024, +0.095] from u4800
   to u4900) when a guard bug cut the phase; KL stayed small (approx_kl mean 0.0020, clip fraction 0.016).
3. **Guard: two consecutive evaluations below the best, each with a paired interval entirely below zero.** Done
   (`fool_guard.drop_from_best`). The old rule had a bug, not only a noise problem: it took the best over ALL rows and
   then the last two rows *other than the best*, so when the newest evaluation was itself a new best it compared the
   two rows before it with it and fired. **Both of run 1's step-downs were exactly that** (u4700/u4800 against the new
   best u4900; u5000/u5100 against the new best u5200). The new rule takes the last two rows, requires both to be in the
   current phase, and compares each with the best row *before* them. Replayed on run 1's real per-seed evaluations
   (`tests/data/run1-evals.json`, A0 and A10, one-phase and run 1's real phases): it never fires — correct, the data
   show no significant drop from the best (largest: u5600 vs u5200 −0.037 [−0.080, +0.006]). Kept as before:
   non-finite loss, throughput collapse, regression against the start, the unit cap. **Deviation:** the regression
   rule on the A0 watch uses a 0.05 minimum drop instead of 0.01 (`REG_MIN_DROP_A0`), because the run is now steering
   for A10 and a small A0 loss is not a reason to stop; the A10 primary keeps 0.01. `DROP=0`: the interval decides.
4. **Evaluation.** As asked: `fool-a10-dev-s128` every 100 updates (periodic, the primary curve, also selects
   `best.pt`), `fool-a0-dev-s128` every 300 (fixed-endpoint with pinned checkpoints), and the new frozen set
   `fool-a10-ab-s512` (id `fool-a10-ab-v1`, 512 games, seeds E1A10FA001..512, role `ab`, sha256 01f880f9…; checked
   disjoint from every committed set by seed text; pinned in the frozen-set test). Role `ab` puts it in the trainer's
   isolation guard, so no training start can ever use one of its games. It is evaluated only in stage 2, first, on the
   newest checkpoint and on the start (`/content/sts2/start/s-fool-u5700.pt`, the copy that checkpoint pruning never
   touches), then compared game by game (`evals/final/compare-ab.*`, and in the summary).
5. **Budget 60 units, one runtime, the same independent stops**, plus the Tokyo backstop as a standard step: the new
   `fool_provision.sh backstop SESSION` writes and starts `~/sts2keep/backstop_SESSION.sh` (the exact script run 1 used,
   now generated from the state file; dry-run checked).
6. **Stage 0 = short re-check.** `SMOKE_PLAN="1"`: one session of one update with an evaluation on each set
   (`SMOKE_EVERY=1`, `SMOKE_AT_EVERY=1`), compile + bf16 + all inputs, the alert probe and its upload, the start's two
   baselines against run 1's own GPU numbers (`REF_A10` 0.4586, `REF_A0` 0.7549, tolerance 0.03). Not repeated: the
   two-session resume check (passed on the GPU in run 1; the main run's first session is itself a resume). The
   throughput check uses run 1's measured 19.3 s per update (`S_PER_UPDATE_REF`), because the single smoke row holds
   the compile.

Other choices: the launcher is not forked; every difference is a `line.env` parameter with run 1's value as the
default (`ASCENSION`, `START_MODE`, `EVAL_SET`, `EVAL_AT_SET`, `REF_A0`, `REF_A10`, `SMOKE_PLAN`, `SMOKE_EVERY`,
`SMOKE_AT_EVERY`, `AB_SET`, `AB_EV_S`, `REG_MIN_DROP_<TAG>`, `S_PER_UPDATE_REF`, `START_DESC`, plus `STUDENT_NAME`,
`START_UPDATE`, `STUDENT_BLOB`, `STUDENT_SHA256` in `fool_provision.sh`).

## Commands (Mac)

```bash
cd <worktree of train/fool-run-02>
set -a; . scripts/colab/fool/run2.env; set +a
P=scripts/colab/fool/fool_provision.sh
colab --auth=adc usage                              # balance first (about 110 expected); nothing else may run
$P new sts2f2                                       # the budget clock starts here
$P keepalive sts2f2                                 # at once
$P backstop sts2f2                                  # at once: colab stop at creation + 60/6.75 h - 2 min
$P stage sts2f2 tmp/colab/sts2fool-<sha>.tar.gz     # bundle + key + line.env; fetches pinned-0005700.pt, checks sha256 070cb028...
$P start sts2f2
scripts/colab/fool/fool_fetch.sh status fool-a10-02     # any time, read-only
scripts/colab/fool/fool_fetch.sh results fool-a10-02    # after final/DONE
```

The bundle is built from the branch head: `AOT_SO=tmp/colab/aot/aa0929959230/Sts2Sim.Vec.so
scripts/colab/fool/fool_bundle.sh`. The simulator sources are unchanged since run 1 (same AOT key `aa0929959230`), so
the library is run 1's own (sha256 0f3f15cd…, GLIBC_2.34, built on the team server); no new server build was needed.
Every subcommand has `--dry-run`.

## What was checked here (no GPU, no cloud)

- Unit tests `scripts/colab/fool/tests/test_fool_py.py` (guard, replay of run 1, sets from line.env, A0 margin, report
  with the A/B headline, stage-0 checks) and the stub chain test `tests/test_fool_chain.sh` (run 1's nine scenarios
  plus run 2: checkpoint start, A10 in every session, swapped sets, one-update stage 0, two-phase plan, A/B
  evaluations of final and start with 512 games, the paired rule stepping down and stopping): see the status section.
- `--dry-run` of `fool_go.sh` + `fool_chain.sh` with run 2's `line.env`, `fool_provision.sh` (new, keepalive,
  backstop, stage, start, status), `fool_bundle.sh`, `fool_fetch.sh`.
- Seed-set tests (`sim/tools/eval/tests/test_seedsets.py`, the new set frozen and disjoint).
- Team server (4 cpus): the train / vec / eval suites at the branch head, and a CPU smoke: run 1's u5400 checkpoint (run before
  run 1 had finished; u5700 has the same architecture and file size)
  resumed at Ascension 10 with the chain's stage-1 flag list (CPU sizes appended), one update, the periodic A10 and
  fixed-endpoint A0 evaluations, the evaluator on 16 games of the new set, and the isolation guard listing
  `fool-a10-ab-v1`. Results: see the status section.

## What stays unverified until the run

- Speed at A10 on the GPU (all hour and update counts use run 1's A0 speed); whether 5e-5 is right for A10 (the
  operator signals of run 1's plan still apply: raise only if approx_kl stays under 0.001 and the A10 test is flat
  after about 300 updates; lower if approx_kl stays above 0.01).
- That the start reproduces 0.4586 / 0.7549 on the new runtime (run 1's CUDA evaluations were reproducible at 0.3660
  / 0.2618 against the CPU, so this is expected).
- The 512-game evaluations on the GPU (time is estimated from run 1: 128 A10 games took 30–38 s, so about 2.5 min per
  512; budgeted 20 min each at most).
- The paired rule's false-alarm rate on A10 noise (it never fired on run 1's A0 or A10 sequences; the comparison with a
  best-so-far is still biased toward firing when many evaluations are taken).
- Ascension 10 rules in the simulator above Ascension 1 are ported from source, not checked against the real game.

## Status at hand-over (2026-11-15 ~05:00 UTC)

- Run 1 ended normally (final/DONE 04:03:18; runtime stopped by the keep-alive at 04:05:53; no session listed at
  04:08); balance 114.95 units (run 1 cost 54.74). Run 2 at 60 units leaves about 55.
- Tests: `test_fool_py.py` 31 OK (incl. the run-1 replay on all 15 A0 and 5 A10 evaluations); `test_fool_chain.sh`
  77 passed / 0 failed; seed-set tests 17 passed (Mac). Team server at 8c24414 (4 cpus): train 479 passed / 1
  skipped, vec 136 passed, eval 88 passed, build ok. Commits after 8c24414 touch only `scripts/colab/fool/`
  (run2.env, the chain's empty-evals.jsonl line, the test fixture) and this document.
- Found on the way: a run-1 checkpoint carries run 1's `best_eval` (fool-a0, 0.785); resumed in a fresh run
  directory the trainer would keep it, so no A10 evaluation could ever write `best.pt`. The chain now creates an
  empty `evals.jsonl` before the first session in checkpoint mode (the trainer then recomputes the best from this
  run's rows). `best.pt` is only used for the extra "selected" line of the report, never for the headline.
- Bundle: `tmp/colab/sts2fool-666bc815f7.tar.gz` (6,709,724 bytes, sha256 39fc2922…, 53 files, `aot_present` true,
  GLIBC_2.34, library sha256 0f3f15cd…, includes `seedsets/fool-a10-ab-s512.json`). Not uploaded.
- CPU smoke on the team server (4 cpus, run 1's u5400 checkpoint, the chain's stage-1 flags at Ascension 10, CPU
  sizes appended, `--allow-big-local`): the resume from update 5400 works (all three input sets, the effect tables of
  the checkpoint equal the library's, every monitor group incl. the Fool outlets, the reference policy loads); the
  isolation guard skips 1,944 run seeds of 13 holdout sets including `fool-a10-ab-v1`; one update at A10
  (checkpoint 5401 written); the periodic evaluation on fool-a10-dev: 0.4502 (run 1's GPU number for u5400: 0.4463);
  the fixed-endpoint evaluation on fool-a0-dev: 0.7712 (GPU u5400: 0.7663); the evaluator on the first 16 games of
  the new set: 16 games, 0 wins, mean 0.485. Not seen: the metrics row of that update (the ssh carrying the run
  dropped after 50 minutes and the container ended before writing it), so the monitor fields of an A10 update were
  not inspected on the CPU (the stub tests and run 1 cover the fields; stage 0 checks them on the GPU).
- The resume also confirmed the `best_eval` carry-over named above ("best_eval from checkpoint" in a fresh directory).

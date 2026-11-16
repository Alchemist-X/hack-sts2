#!/bin/bash
# test_fool_chain.sh — stub test of fool_chain.sh / fool_go.sh (no torch, no GPU, no bucket, no network; bash >= 3.2 +
# python3). The trainer, the evaluator and the CUDA check are tests/stubs.py; SYNC=0, so the alert push runs dry.
# Scenarios:
#   1 normal: stage 0 (transplant x3, CUDA check, two baselines, two smoke sessions, PASS) -> W -> M1 M2 M3 -> final
#     evals, compares, Chinese report; one ": done" line, the last; a re-run trains nothing more and still ends done
#   2 stage 0 fails (CUDA check): no main session, STAGE0_FAIL, last line "stage 0 failed ...: done"
#   3 regression against the start: the guard stops training, the final stage runs, stop reason recorded
#   4 non-finite loss twice: the first moves to the next learning-rate phase (lower lr), the second stops training
#   5 throughput collapse: restart first, then stop
#   6 training deadline already past: no main session, final stage; 7 hard end past: nothing runs, ends at once
#   8 --dry-run of the chain and of fool_go.sh: nothing written
#   9 fool_go.sh dead-man: a chain hanging past the hard end is killed and the log still ends in ": done"
#  10 run 2 (line.env only): checkpoint start, Ascension 10, swapped sets, one-update stage 0, two-phase plan, the A/B
#     set in the final stage; 10b the paired drop-from-best rule on the primary set (fool-a10); 10c / 10d the stage-0
#     tolerance BASE_TOL from line.env (0.10 passes a start 0.07 off its REF, the default 0.03 fails it); 10e INPUTS_V3=1:
#     --inputs-v3 in every trainer session (smoke and main) without EXTRA, the CUDA check called with --inputs-v3 and
#     --expect-effect-columns 541, stage 0 passes with the v3 checks; 10f INPUTS_V3=1 and a CUDA check that does not
#     assert v3: stage 0 fails, no main session; 10g INPUTS_V3=1 with START_MODE transplant is refused; 10h INPUTS_V3
#     unset: no session carries --inputs-v3
#  11 runs fool-a10-10 / -11 (2026-11-16): the 512-game fool-a10-ab-s512 as the periodic set, fool-a10-dev-s128 as the
#     watch set (both A10: separate directories a10ab / a10), stage-0 references by role (REF_EVAL / REF_EVAL_AT win over
#     a decoy REF_A10), the new fool-a10-ab2-s512 as the final-only A/B set, inputs v3; 11b a regression on the 512-game
#     periodic set stops training; 11c the control arm (same, no INPUTS_V3): no --inputs-v3 anywhere; 11d two sets
#     with one tag, and an A/B set that is also an in-training set, are refused before anything runs
# Usage: bash scripts/colab/fool/tests/test_fool_chain.sh   (exit 0 = every check passed)
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FD="$(cd "$HERE/.." && pwd)"
T=$(mktemp -d "${TMPDIR:-/tmp}/fool-test.XXXXXX"); [ -n "${KEEP:-}" ] && echo "keeping $T" || trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "  ok   $*"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $*"; }
check() { local w=$1; shift; if "$@"; then ok "$w"; else bad "$w"; fi; }
not() { ! "$@"; }
BUDGET_S=$(python3 -c 'print(int(60 / 6.7 * 3600))')
mkspec() {   # NAME CREATED [extra KEY=VALUE lines...]
  local n=$1 c=$2; shift 2
  mkdir -p "$T/$n/sts" "$T/$n/bundle"; echo student > "$T/$n/student.pt"
  { echo "BUNDLE=$T/$n/bundle"; echo "RUN=$T/$n/runs/r1"; echo "STUDENT=$T/$n/student.pt"; echo "CREATED=$c"
    echo "STS=$T/$n/sts"; echo "SYNC=0"; echo "DEVICE=cpu"; echo "TAG=t"
    echo "TRAIN=\"python3 $HERE/stubs.py train\""; echo "EV=\"python3 $HERE/stubs.py ev\""
    echo "CUDA_CHECK=\"python3 $HERE/stubs.py cuda\""
    echo "WD_POLL=1"; echo "STATUS_EVERY_S=1"; echo "SESSION_MAX=2"; echo "RECONT_H=0"; echo 'RETRY_SLEEPS="0"'
    echo "START_MARGIN_S=0"; echo "EVAL_EVERY=20"; echo "EVAL_AT_EVERY=60"; echo "WARM_U=10"
    for kv in "$@"; do echo "$kv"; done; } > "$T/$n/line.env"
}
runchain() { local n=$1; shift; (cd "$T" && env STUB_CALLS="$T/$n/calls" "$@" bash "$FD/fool_chain.sh" "$T/$n/line.env" > "$T/$n/log" 2>&1); }
lastline() { tail -n 1 "$T/$1/log"; }
ndone() { grep -c ": done$" "$T/$1/log"; }
NOW=$(date +%s)

echo "== 1 normal run + re-run"
mkspec n1 $((NOW - 600))
runchain n1
R=$T/n1/runs/r1
check "ends with done" test "$(lastline n1 | sed 's/.*fool-t: //')" = "done"
check "exactly one done line" test "$(ndone n1)" = 1
check "stage 0 passed" test -f "$R/STAGE0_PASS"
check "start checkpoint made by 3 transplants" grep -q "transplant-inputstransplant-effectstransplant-fool" "$R/checkpoints/ckpt-0004440.pt"
check "baselines" test -f "$R/evals/baseline/a0/report.json" -a -f "$R/evals/baseline/a10/report.json"
check "smoke resumed to 4449" grep -q '"update": 4449' "$R-smoke/status.json"
check "smoke alert pushed (dry-run)" grep -q '"pushed": "dry-run"' "$R-smoke/alerts-pushed.jsonl"
check "phases W M1 M2 M3" test "$(python3 -c 'import json,sys; print(" ".join(json.loads(l)["name"] for l in open(sys.argv[1])))' "$R/phases.jsonl")" = "W M1 M2 M3"
check "lr per phase" test "$(grep -o 'lr=[0-9e.-]*' "$T/n1/calls" | sort -u | tr '\n' ' ')" = "lr=1.25e-5 lr=1e-5 lr=2.5e-5 lr=5e-5 "
check "W session targets 4450" grep -q "mu=4450 lr=1e-5" "$T/n1/calls"
check "final evals" test -f "$R/evals/final/a0/report.json" -a -f "$R/evals/final/a10/report.json"
check "compare files" test -f "$R/evals/final/compare-a0.json" -a -f "$R/evals/final/compare-a10.json"
check "chinese report" grep -q "愚者（FOOL）训练结果" "$R/final/summary.md"
check "report verdict higher" grep -q "高于起点" "$R/final/summary.md"
check "status file" test -f "$R/fool-status.json"
check "TRAINING_OVER" test -f "$R/TRAINING_OVER"
n_before=$(wc -l < "$T/n1/calls")
runchain n1
check "re-run: no new trainer session" test "$(wc -l < "$T/n1/calls")" = "$n_before"
check "re-run: ends with done" test "$(lastline n1 | sed 's/.*fool-t: //')" = "done"

echo "== 2 stage 0 fails"
mkspec n2 $((NOW - 600))
runchain n2 STUB_CUDA_OK=0
check "STAGE0_FAIL" test -f "$T/n2/runs/r1/STAGE0_FAIL"
check "no main session" not grep -q "run=r1 " "$T/n2/calls"
check "last line stage 0 failed" grep -q "stage 0 failed (smoke checks (see stage0.json)): done$" <(lastline n2)
check "one done line" test "$(ndone n2)" = 1

echo "== 3 regression against the start (a step down right after the warm-up)"
mkspec n3 $((NOW - 600))
runchain n3 STUB_SLOPE=0 STUB_STEP=-0.06
check "guard stopped training" grep -q '"action": "stop_training", "rule": "regression_vs_start"' "$T/n3/runs/r1/guard.jsonl"
check "no drop-from-best before it" not grep -q "drop_from_best" "$T/n3/runs/r1/guard.jsonl"
check "stop reason" grep -q "regression_vs_start" "$T/n3/runs/r1/final/stop_reason.txt"
check "final stage ran" test -f "$T/n3/runs/r1/final/summary.md"
check "report says lower" grep -q "低于起点" "$T/n3/runs/r1/final/summary.md"
check "ends done" test "$(lastline n3 | sed 's/.*fool-t: //')" = "done"
echo "== 3b steady decline: drop from the best lowers the rate, then stops in the last phase"
mkspec n3b $((NOW - 600))
runchain n3b STUB_SLOPE=-0.0004
check "next phase on the drop" grep -q '"action": "next_phase", "rule": "drop_from_best"' "$T/n3b/runs/r1/guard.jsonl"
check "stop in the last phase" grep -q '"action": "stop_training", "rule": "drop_from_best"' "$T/n3b/runs/r1/guard.jsonl"
check "ends done" test "$(lastline n3b | sed 's/.*fool-t: //')" = "done"

echo "== 4 non-finite loss twice"
mkspec n4 $((NOW - 600))
runchain n4 STUB_NAN="4470 4545"
G=$T/n4/runs/r1/guard.jsonl
check "first: next phase" grep -q '"action": "next_phase", "rule": "nonfinite"' "$G"
check "second: stop" grep -q '"action": "stop_training", "rule": "nonfinite"' "$G"
check "M1 ended by the guard" grep -q '"name": "M1".*next phase: nonfinite' "$T/n4/runs/r1/phases.jsonl"
check "M2 ran at 2.5e-5" grep -q "lr=2.5e-5" "$T/n4/calls"
check "M3 never ran" not grep -q "lr=1.25e-5" "$T/n4/calls"
check "ends done" test "$(lastline n4 | sed 's/.*fool-t: //')" = "done"

echo "== 5 throughput collapse"
mkspec n5 $((NOW - 600))
runchain n5 STUB_N=60 STUB_COLLAPSE_AT=4520
check "restart first" grep -q '"action": "restart", "rule": "throughput_collapse"' "$T/n5/runs/r1/guard.jsonl"
check "then stop" grep -q '"action": "stop_training", "rule": "throughput_collapse"' "$T/n5/runs/r1/guard.jsonl"
check "ends done" test "$(lastline n5 | sed 's/.*fool-t: //')" = "done"

echo "== 6 training deadline past (restart after stage 0) / 6b no time for stage 0 / 7 hard end past"
mkspec n6 $((NOW - BUDGET_S + 900 + 1800 - 120))
mkdir -p "$T/n6/runs/r1/checkpoints"; echo x > "$T/n6/runs/r1/checkpoints/ckpt-0004440.pt"; date > "$T/n6/runs/r1/STAGE0_PASS"
runchain n6
check "6: no trainer session" test ! -f "$T/n6/calls"
check "6: final evals" test -f "$T/n6/runs/r1/evals/final/a0/report.json"
check "6: ends done" test "$(lastline n6 | sed 's/.*fool-t: //')" = "done"
mkspec n6b $((NOW - BUDGET_S + 900 + 1800 - 120))
runchain n6b
check "6b: stage 0 fails on throughput (no training time)" grep -q "FAIL throughput" "$T/n6b/log"
check "6b: no main session" not grep -q "run=r1 " "$T/n6b/calls"
mkspec n7 $((NOW - BUDGET_S))
runchain n7
check "7: nothing ran" test ! -f "$T/n7/calls"
check "7: budget exhausted" grep -q "budget exhausted before the start: done$" <(lastline n7)

echo "== 10 run 2: a checkpoint start at Ascension 10, swapped sets, one-update stage 0, plan-only lr, A/B set at the end"
mkspec n10 $((NOW - 600)) START_MODE=checkpoint ASCENSION=10 EVAL_SET=fool-a10-dev-s128 EVAL_AT_SET=fool-a0-dev-s128 \
  REF_A0=0.366 REF_A10=0.262 'SMOKE_PLAN="1"' SMOKE_EVERY=1 SMOKE_AT_EVERY=1 AB_SET=fool-a10-ab-s512 \
  'LR_PLAN="5e-5:0.67 2.5e-5:0.33"' WARM_LR=1.25e-5 REG_MIN_DROP_A0=0.05 S_PER_UPDATE_REF=19.3
runchain n10
R=$T/n10/runs/r1
check "10: ends with done" test "$(lastline n10 | sed 's/.*fool-t: //')" = "done"
check "10: exactly one done line" test "$(ndone n10)" = 1
check "10: start copied, not converted" test "$(cat "$R/checkpoints/ckpt-0004440.pt")" = "student"
check "10: no transplant" not grep -q "transplant" "$R/checkpoints/ckpt-0004440.pt"
check "10: run-1 best_eval not carried (evals.jsonl made before the first session)" test -f "$R/evals.jsonl"
check "10: best.pt written in run 2" test -f "$R/checkpoints/best.pt"
check "10: stage 0 passed" test -f "$R/STAGE0_PASS"
check "10: smoke = one update" grep -q '"update": 4441' "$R-smoke/status.json"
check "10: one smoke session" test "$(grep -c 'run=r1-smoke ' "$T/n10/calls")" = 1
check "10: stage 0 baseline vs REF" grep -q "line.env REF_A10" "$R/stage0.json"
check "10: every session at A10" not grep -q "asc=0" "$T/n10/calls"
check "10: primary set a10, watch a0" grep -q "run=r1 .*ev=fool-a10-dev-s128 at=fool-a0-dev-s128" "$T/n10/calls"
check "10: phases W M1 M2" test "$(python3 -c 'import json,sys; print(" ".join(json.loads(l)["name"] for l in open(sys.argv[1])))' "$R/phases.jsonl")" = "W M1 M2"
check "10: lr plan" test "$(grep 'run=r1 ' "$T/n10/calls" | grep -o 'lr=[0-9e.-]*' | sort -u | tr '\n' ' ')" = "lr=1.25e-5 lr=2.5e-5 lr=5e-5 "
check "10: A/B final + start" test -f "$R/evals/final/ab-final/report.json" -a -f "$R/evals/final/ab-start/report.json"
check "10: A/B 512 games" test "$(ls "$R/evals/final/ab-final/games" | wc -l | tr -d ' ')" = 512
check "10: A/B compare" test -f "$R/evals/final/compare-ab.json"
check "10: final dev evals" test -f "$R/evals/final/a10/report.json" -a -f "$R/evals/final/a0/report.json"
check "10: report headline A/B" grep -q "主结论" "$R/final/summary.md"
check "10: report says A10 training" grep -q "训练难度 A10" "$R/final/summary.md"
check "10: no guard step on a rising run" test ! -s "$R/guard.jsonl"
echo "== 10b run 2 with a steady decline on the primary set: the paired rule steps down, then stops in the last phase"
mkspec n10b $((NOW - 600)) START_MODE=checkpoint ASCENSION=10 EVAL_SET=fool-a10-dev-s128 EVAL_AT_SET=fool-a0-dev-s128 \
  REF_A0=0.366 REF_A10=0.262 'SMOKE_PLAN="1"' SMOKE_EVERY=1 SMOKE_AT_EVERY=1 AB_SET=fool-a10-ab-s512 \
  'LR_PLAN="5e-5:0.67 2.5e-5:0.33"' WARM_LR=1.25e-5 REG_MIN_DROP_A0=0.05 S_PER_UPDATE_REF=19.3
runchain n10b STUB_SLOPE=-0.0004
check "10b: next phase on fool-a10" grep -q '"action": "next_phase", "rule": "drop_from_best", "reason": "fool-a10-dev-s128' "$T/n10b/runs/r1/guard.jsonl"
check "10b: ends done" test "$(lastline n10b | sed 's/.*fool-t: //')" = "done"

echo "== 10c/10d stage-0 tolerance from line.env: a start 0.07 off its REF passes with BASE_TOL=0.10, fails at the default"
for n in n10c n10d; do
  tol=; [ $n = n10c ] && tol=BASE_TOL=0.10
  mkspec $n $((NOW - 600)) START_MODE=checkpoint ASCENSION=10 EVAL_SET=fool-a10-dev-s128 EVAL_AT_SET=fool-a0-dev-s128 \
    REF_A0=0.366 REF_A10=0.332 'SMOKE_PLAN="1"' SMOKE_EVERY=1 SMOKE_AT_EVERY=1 \
    'LR_PLAN="5e-5:0.67 2.5e-5:0.33"' WARM_LR=1.25e-5 S_PER_UPDATE_REF=19.3 $tol
  runchain $n
done
check "10c: stage 0 passed" test -f "$T/n10c/runs/r1/STAGE0_PASS"
check "10c: tolerance 0.1 used" grep -q "tolerance 0.1)" "$T/n10c/runs/r1/stage0.json"
(bash "$FD/fool_chain.sh" "$T/n10c/line.env" --dry-run > "$T/n10c/dry" 2>&1)
check "10c: chain dry-run names it" grep -q "tolerance 0.10)" "$T/n10c/dry"
check "10d: stage 0 failed" test -f "$T/n10d/runs/r1/STAGE0_FAIL"
check "10d: default tolerance 0.03" grep -q "tolerance 0.03)" "$T/n10d/runs/r1/stage0.json"
check "10d: no main session" not grep -q "run=r1 " "$T/n10d/calls"
check "10d: ends stage 0 failed, done" grep -q "stage 0 failed (smoke checks (see stage0.json)): done$" <(lastline n10d)

echo "== 10e-10h inputs v3 (INPUTS_V3 in line.env)"
V3SPEC=(START_MODE=checkpoint ASCENSION=10 EVAL_SET=fool-a10-dev-s128 EVAL_AT_SET=fool-a0-dev-s128 REF_A0=0.366
        REF_A10=0.262 'SMOKE_PLAN="1"' SMOKE_EVERY=1 SMOKE_AT_EVERY=1 'LR_PLAN="5e-5:0.67 2.5e-5:0.33"' WARM_LR=5e-5
        S_PER_UPDATE_REF=19.3 'EXTRA="--sample-seed 5"')
mkspec n10e $((NOW - 600)) "${V3SPEC[@]}" INPUTS_V3=1 EFFECT_COLS=541
runchain n10e STUB_CUDA_ARGS="$T/n10e/cuda_args"
R=$T/n10e/runs/r1
check "10e: ends with done" test "$(lastline n10e | sed 's/.*fool-t: //')" = "done"
check "10e: stage 0 passed" test -f "$R/STAGE0_PASS"
check "10e: inputs_v3 check ok in stage0.json" python3 -c 'import json,sys; c={x["check"]: x for x in json.load(open(sys.argv[1]))["checks"]}; sys.exit(0 if c["inputs_v3"]["ok"] and not c["inputs_v3"]["warn_only"] else 1)' "$R/stage0.json"
check "10e: main sessions ran" grep -q "run=r1 " "$T/n10e/calls"
check "10e: every trainer session has --inputs-v3" not grep -q "v3=0" "$T/n10e/calls"
check "10e: smoke session has --inputs-v3" grep -q "run=r1-smoke .*v3=1" "$T/n10e/calls"
check "10e: CUDA check got --inputs-v3 --expect-effect-columns 541" grep -q -- "--inputs-v3 --expect-effect-columns 541" "$T/n10e/cuda_args"
(bash "$FD/fool_chain.sh" "$T/n10e/line.env" --dry-run > "$T/n10e/dry" 2>&1)
check "10e: chain dry-run says inputs v3 ON" grep -q "inputs v3: ON" "$T/n10e/dry"
check "10e: dry-run first main session has --inputs-v3" grep -q "first main session: .*--inputs-v3" "$T/n10e/dry"
mkspec n10f $((NOW - 600)) "${V3SPEC[@]}" INPUTS_V3=1
runchain n10f STUB_CUDA_V3=0
check "10f: stage 0 failed (CUDA check without v3 assertions)" test -f "$T/n10f/runs/r1/STAGE0_FAIL"
check "10f: inputs_v3 FAIL named" grep -q "FAIL inputs_v3" "$T/n10f/log"
check "10f: no main session" not grep -q "run=r1 " "$T/n10f/calls"
mkspec n10g $((NOW - 600)) INPUTS_V3=1
runchain n10g
check "10g: transplant start refused" grep -q "INPUTS_V3=1 needs START_MODE checkpoint.*: done$" <(lastline n10g)
check "10g: nothing ran" test ! -f "$T/n10g/calls"
mkspec n10h $((NOW - 600)) "${V3SPEC[@]}"
runchain n10h
check "10h: stage 0 passed without v3" test -f "$T/n10h/runs/r1/STAGE0_PASS"
check "10h: no session has --inputs-v3" not grep -q "v3=1" "$T/n10h/calls"

echo "== inputs v4 independent and combined launcher flags"
for v3 in 0 1; do
  tag="n4$v3"
  mkspec "$tag" $((NOW - 600)) "${V3SPEC[@]}" INPUTS_V3=$v3 INPUTS_V4=1
  runchain "$tag" STUB_CUDA_ARGS="$T/$tag/cuda_args"
  check "$tag: stage 0 passed" test -f "$T/$tag/runs/r1/STAGE0_PASS"
  check "$tag: every session v4" not grep -q "v4=0" "$T/$tag/calls"
  check "$tag: CUDA v4" grep -q -- "--inputs-v4" "$T/$tag/cuda_args"
done
mkspec n4bad $((NOW - 600)) "${V3SPEC[@]}" INPUTS_V4=1
runchain n4bad STUB_CUDA_V4=0
check "v4 missing CUDA assertions refused" test -f "$T/n4bad/runs/r1/STAGE0_FAIL"

echo "== 11 runs fool-a10-10 / -11: 512-game periodic set, 128-game watch set, new final-only A/B set, inputs v3"
R3SPEC=(START_MODE=checkpoint ASCENSION=10 EVAL_SET=fool-a10-ab-s512 EVAL_AT_SET=fool-a10-dev-s128 REF_EVAL=0.262
        REF_EVAL_AT=0.262 REF_A10=0.9 REF_A0=0.9 'SMOKE_PLAN="1"' SMOKE_EVERY=1 SMOKE_AT_EVERY=1 AB_SET=fool-a10-ab2-s512
        'LR_PLAN="5e-5:0.70 2.5e-5:0.30"' WARM_LR=5e-5 S_PER_UPDATE_REF=19.3 EFFECT_COLS=541 'EXTRA="--sample-seed 7"')
mkspec n11 $((NOW - 600)) "${R3SPEC[@]}" INPUTS_V3=1
runchain n11
R=$T/n11/runs/r1
ngames() { ls "$1/games" 2>/dev/null | wc -l | tr -d ' '; }
check "11: ends with done" test "$(lastline n11 | sed 's/.*fool-t: //')" = "done"
check "11: exactly one done line" test "$(ndone n11)" = 1
check "11: stage 0 passed (role references, not the decoy REF_A10)" test -f "$R/STAGE0_PASS"
check "11: stage0 names REF_EVAL for the periodic set" grep -q "fool-a10-ab-s512 (periodic): 512 games (want 512), mean 0.2620 (line.env REF_EVAL 0.262" "$R/stage0.json"
check "11: stage0 names REF_EVAL_AT for the watch set" grep -q "fool-a10-dev-s128 (watch): 128 games (want 128), mean 0.2620 (line.env REF_EVAL_AT 0.262" "$R/stage0.json"
check "11: baseline a10ab = 512 games" test "$(ngames "$R/evals/baseline/a10ab")" = 512
check "11: baseline a10 = 128 games" test "$(ngames "$R/evals/baseline/a10")" = 128
check "11: no a0 directory" test ! -e "$R/evals/baseline/a0" -a ! -e "$R/evals/final/a0"
check "11: main sessions: periodic ab-s512, watch dev-s128" grep -q "run=r1 .*ev=fool-a10-ab-s512 at=fool-a10-dev-s128 v3=1" "$T/n11/calls"
check "11: every session has --inputs-v3" not grep -q "v3=0" "$T/n11/calls"
check "11: in-training periodic rows are 512 games" python3 -c 'import json,sys; r=[json.loads(l) for l in open(sys.argv[1])]; p=[x for x in r if x["seedset"]=="fool-a10-ab-s512"]; w=[x for x in r if x["seedset"]=="fool-a10-dev-s128"]; sys.exit(0 if p and w and all(x["games"]==512 and not x.get("eval_at") for x in p) and all(x["games"]==128 and x.get("eval_at") for x in w) else 1)' "$R/evals.jsonl"
check "11: final a10ab 512 + a10 128" test "$(ngames "$R/evals/final/a10ab")" = 512 -a "$(ngames "$R/evals/final/a10")" = 128
check "11: compare files per tag" test -f "$R/evals/final/compare-a10ab.json" -a -f "$R/evals/final/compare-a10.json" -a -f "$R/evals/final/compare-ab.json"
check "11: final A/B on the new set (F1A10FB, 512 games)" test "$(ls "$R/evals/final/ab-final/games" | grep -c F1A10FB)" = 512 -a "$(ls "$R/evals/final/ab-start/games" | grep -c F1A10FB)" = 512
check "11: no in-training row on the A/B set" not grep -q "fool-a10-ab2-s512" "$R/evals.jsonl"
check "11: report headline names the new final set" grep -q "主结论（最终测试集 fool-a10-ab2-s512，512 个冻结种子，训练中从未使用" "$R/final/summary.md"
check "11: report names the periodic set" grep -q "训练中每 20 次更新在 fool-a10-ab-s512（512 局）上评测" "$R/final/summary.md"
check "11: report names the watch set" grep -q "fool-a10-dev-s128（128 局）每 60 次更新评测一次" "$R/final/summary.md"
check "11: report wins line per set" grep -q "通关局数（最终检查点）：fool-a10-ab-s512 0 / 512，fool-a10-dev-s128 0 / 128，fool-a10-ab2-s512 0 / 512" "$R/final/summary.md"
check "11: report has no A0 row" not grep -q "A0（基础难度）" "$R/final/summary.md"
check "11: status names both sets" grep -q "a10ab (fool-a10-ab-s512, periodic)" "$R/fool-status.txt"
check "11: status watch line" grep -q "a10 (fool-a10-dev-s128, watch)" "$R/fool-status.txt"
(bash "$FD/fool_chain.sh" "$T/n11/line.env" --dry-run > "$T/n11/dry" 2>&1)
check "11: dry-run references by role" grep -q "reference fool-a10-ab-s512 0.262 / fool-a10-dev-s128 0.262" "$T/n11/dry"
check "11: dry-run names the A/B set" grep -q "final-only A/B set: fool-a10-ab2-s512" "$T/n11/dry"
echo "== 11b regression on the 512-game periodic set"
mkspec n11b $((NOW - 600)) "${R3SPEC[@]}" INPUTS_V3=1 REG_GRACE_U=60     # a two-phase plan has fewer stub updates
runchain n11b STUB_SLOPE=0 STUB_STEP=-0.06
check "11b: regression stop on fool-a10-ab-s512" grep -q '"action": "stop_training", "rule": "regression_vs_start", "reason": "fool-a10-ab-s512' "$T/n11b/runs/r1/guard.jsonl"
check "11b: ends done" test "$(lastline n11b | sed 's/.*fool-t: //')" = "done"
echo "== 11c control arm: same spec without INPUTS_V3"
mkspec n11c $((NOW - 600)) "${R3SPEC[@]}"
runchain n11c
check "11c: stage 0 passed" test -f "$T/n11c/runs/r1/STAGE0_PASS"
check "11c: main sessions ran" grep -q "run=r1 .*ev=fool-a10-ab-s512 at=fool-a10-dev-s128 v3=0" "$T/n11c/calls"
check "11c: no session has --inputs-v3" not grep -q "v3=1" "$T/n11c/calls"
check "11c: final A/B on the new set" test -f "$T/n11c/runs/r1/evals/final/compare-ab.json"
echo "== 11d refused layouts"
mkspec n11d $((NOW - 600)) START_MODE=checkpoint EVAL_SET=fool-a10-dev-s128 EVAL_AT_SET=fool-a10-dev-s64
runchain n11d
check "11d: one tag for two sets refused" grep -q "share the directory tag 'a10': done$" <(lastline n11d)
check "11d: nothing ran" test ! -f "$T/n11d/calls"
mkspec n11e $((NOW - 600)) START_MODE=checkpoint EVAL_SET=fool-a10-ab-s512 EVAL_AT_SET=fool-a10-dev-s128 AB_SET=fool-a10-ab-s512
runchain n11e
check "11e: A/B set used in training refused" grep -q "AB_SET fool-a10-ab-s512 is also an in-training set.*: done$" <(lastline n11e)
check "11e: nothing ran" test ! -f "$T/n11e/calls"

echo "== 8 dry-run"
mkspec n8 $((NOW - 600))
(bash "$FD/fool_chain.sh" "$T/n8/line.env" --dry-run > "$T/n8/log" 2>&1)
check "chain dry-run ends done" grep -q "dry-run: done$" <(lastline n8)
check "chain dry-run shows phases" grep -q "phase lr 1.25e-5 until" "$T/n8/log"
check "chain dry-run wrote nothing" test ! -d "$T/n8/runs"
(SPEC=$T/n8/line.env bash "$FD/fool_go.sh" --dry-run > "$T/n8/log2" 2>&1)
check "go dry-run" grep -q "dead-man at" "$T/n8/log2"

echo "== 12 official final search, partial failure, timeout and resume"
SSPEC=("${V3SPEC[@]}" AB_SET=fool-a10-ab-s512 SEARCH_FINAL=S1 SEARCH_FINAL_GAMES=18 SEARCH_FINAL_S=30
       "SEARCH_CHECK=\"python3 $HERE/stubs.py search-check\"" "SEARCH_EVAL=\"python3 $HERE/stubs.py search\"")
mkspec n12 $(( $(date +%s) - 600 )) "${SSPEC[@]}"
(bash "$FD/fool_chain.sh" "$T/n12/line.env" --dry-run > "$T/n12/dry" 2>&1)
check "12: dry-run names preset, subset and cap" grep -q 'SEARCH_FINAL=S1, first 18 games.*cap 30s' "$T/n12/dry"
runchain n12 STUB_SEARCH_SECOND=fail
R=$T/n12/runs/r1
check "12: GPU check passed before training" grep -q '"ok": true' "$R/stage0-search.json"
check "12: partial failure retained 16 games" python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); assert r["games"]==16 and r["status"]=="failed" and r["paired"]["n"]==16 and r["preset"]=="S1"' "$R/evals/final/ab-final-search/report.json"
check "12: ordinary results retained" test -f "$R/evals/final/compare-ab.json" -a -f "$R/evals/final/a0/report.json"
check "12: summary clearly labels S with game count" grep -q 'S 带战斗搜索 S1，16 局（同局 N → S）' "$R/final/summary.md"
check "12: done after failure" test "$(ndone n12)" = 1
marker=$(cat "$R/evals/final/ab-final-search/chunks/000/COMPLETE.json")
runchain n12
check "12: resume finished exact 18 games" python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); assert r["games"]==18 and r["status"]=="complete" and r["paired"]["n"]==18 and abs(r["paired"]["mean"]-.01)<1e-12' "$R/evals/final/ab-final-search/report.json"
check "12: completed chunk reused" test "$(cat "$R/evals/final/ab-final-search/chunks/000/COMPLETE.json")" = "$marker"
mkspec n12t $(( $(date +%s) - 600 )) "${SSPEC[@]}" SEARCH_FINAL_S=10
runchain n12t STUB_SEARCH_SECOND=timeout
check "12t: timeout retained first chunk" python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); assert r["games"]==16 and r["status"]=="timed_out"' "$T/n12t/runs/r1/evals/final/ab-final-search/report.json"
check "12t: timeout ends done" test "$(ndone n12t)" = 1
mkspec n12g $(( $(date +%s) - 600 )) "${SSPEC[@]}"
runchain n12g STUB_SEARCH_CHECK_OK=0
check "12g: broken search check stops before main training" not grep -q 'run=r1 ' "$T/n12g/calls"
check "12g: search check failure ends done" grep -q 'stage 0 failed (fight-search GPU check): done$' <(lastline n12g)
mkspec n12bad $(( $(date +%s) - 600 )) SEARCH_FINAL=S2
runchain n12bad
check "12bad: unknown preset rejected" grep -q "SEARCH_FINAL 'S2' needs S1 or empty" "$T/n12bad/log"
check "off by default: no search result" test ! -e "$T/n1/runs/r1/evals/final/ab-final-search"
check "dry-run shows disabled defaults" grep -q 'SEARCH_FINAL=empty (off), SEARCH_FINAL_GAMES=128, SEARCH_FINAL_S=900' "$T/n8/log"

echo "== 9 dead-man"
mkspec n9 $(( $(date +%s) - BUDGET_S + 900 + 4 ))
(cd "$T" && SPEC=$T/n9/line.env DEADMAN_GRACE_S=2 DEADMAN_POLL=1 STUB_EV_HANG=1 bash "$FD/fool_go.sh" > "$T/n9/log" 2>&1)
check "dead-man fired" grep -q "dead-man: the chain still runs" "$T/n9/log"
check "log ends done" grep -q ": done$" <(lastline n9)
check "no stub left" not pgrep -f "[s]tubs.py ev transplant"

echo "passed $PASS, failed $FAIL"
[ "$FAIL" = 0 ]

#!/bin/bash
# test_kick_chain.sh — pure-bash stub test of kick_chain.sh (no torch, no GPU, no bucket; runs on the Mac or anywhere
# with bash >= 3.2 and python3). Stand-ins: TRAIN = a stub trainer that records its flags and fakes status.json /
# metrics.jsonl / checkpoints; EV = a stub evaluator that writes report.json files; SYNC=0. The real kick_report.py
# runs on the stub output. Scenarios:
#   1 normal: phase order W1 W2 K M T1 T2 T3 with each session's --lr / --max-updates / --max-hours / kick flags,
#     the final evals + compares + report, last line "kick-t: done" and no other line ending in ": done";
#     a re-run skips W and K (reached) and still ends with ": done"
#   2 DEADLINE_EPOCH in the past: no trainer session at all, straight to the final stage (newest checkpoint by update)
#   3 one plain failure in W1: retried with compile unchanged; 3b a compile-related failure: the retry adds
#     --compile off (last flag) for the rest of W1 only
#   4 three failures in a row in K: K is left after 3 sessions (compile off from the second failure on), no M / T,
#     final stage, ": done"
#   5 stall watchdog: a trainer that never writes metrics is killed after WD_FIRST_S; the retry runs with --compile off;
#     5b a trainer that answers the watchdog's SIGTERM with exit 0 still counts as a failure (rc 124)
#   6 smoke mode: one session to --max-updates 12 in <RUN>-smoke with prefix K20S and --compile off last
#   7 the chain killed with SIGTERM mid-session: the trainer is stopped and the last line still ends in ": done"
#   8 M sessions that end with rc 0 early are followed by further sessions (bounded by SESSION_MAX), then the tail
#   9 pip failures before the trainer starts: growing retry pauses, compile off only from the second failure, and
#     SKIP_INSTALL=1 for every session after the first that got past the install
#  10 a hanging final eval is stopped by its time budget and the chain still reports and ends (needs `timeout`)
#  11 bucket on (stand-in uploader / gcs_sync): markers cleared at the start, a FAIL line of gcs_sync --once counts as
#     a failed upload attempt, DONE uploaded; SIGTERM mid-session writes and uploads final/ABORTED
#  12 a fractional DEADLINE_EPOCH is truncated, a garbage one ends the chain at once with ": done"
#  13 the smoke launch command of kick_provision.sh does not see itself as a running chain (the Linux pgrep trap) but
#     does see a real running one
# Usage: bash scripts/colab/kick/test_kick_chain.sh   (exit 0 = all checks passed)
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHAIN=$HERE/kick_chain.sh
REPORT=$HERE/../../analysis/kick_report.py
T=$(mktemp -d "${TMPDIR:-/tmp}/kick-test.XXXXXX")
trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "  ok   $*"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $*"; }
check() { local what=$1; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
not() { ! "$@"; }
no_stub() { ! pgrep -f "[s]tub_train.sh" > /dev/null; }   # no stub trainer process left

# ------------------------------------------------------------------------------------------------ stand-ins
cat > "$T/stub_train.sh" <<'EOF'
#!/bin/bash
# stub trainer: RUN THREADS ENVS flags...; records one line per session in $STUB_CALLS
RUN=$1; shift 3
mu=""; lr=""; mh=""; comp=""; teacher=""; kc=""; kvc=""; kh=""; ka=""; pre=""; last=""; prev=""
for a in "$@"; do
  case "$prev" in
    --max-updates) mu=$a ;; --lr) lr=$a ;; --max-hours) mh=$a ;; --compile) comp=$a ;; --teacher) teacher=$a ;;
    --kick-coef) kc=$a ;; --kick-value-coef) kvc=$a ;; --kick-hold-updates) kh=$a ;; --kick-anneal-updates) ka=$a ;;
    --seed-stream-prefix) pre=$a ;;
  esac
  prev=$a
done
last="${*: -2}"
n=$(( $(cat "$STUB_CALLS" 2>/dev/null | wc -l) + 1 ))
echo "S$n mu=$mu lr=$lr mh=$mh compile=$comp teacher=$teacher kc=$kc kvc=$kvc kh=$kh ka=$ka prefix=$pre run=${RUN##*/} last=[$last] si=${SKIP_INSTALL:-0}" >> "$STUB_CALLS"
mkdir -p "$RUN/checkpoints"
u=$(python3 -I -c 'import json,sys
try: print(int(json.load(open(sys.argv[1]))["update"]))
except Exception: print(0)' "$RUN/status.json")
case " ${STUB_PIPFAIL:-} " in *" $n "*) echo "ERROR: Could not find a version (stub pip failure, session $n)"; exit 1 ;; esac
echo "== python3 -m sts2train.cli train --out $RUN --resume auto (stub)"
case " ${STUB_FAIL:-} " in *" $n "*) echo "stub: injected failure in session $n"; exit 1 ;; esac
case " ${STUB_CFAIL:-} " in *" $n "*) echo "sts2train.ppo.CompiledMismatchError: the compiled PPO update disagrees with eager"; exit 1 ;; esac
case " ${STUB_HANG:-} " in *" $n "*) echo "stub: hanging in session $n"; while :; do sleep 0.2; done ;; esac
case " ${STUB_HANG_GRACE:-} " in *" $n "*)   # one metrics row, then a stall; SIGTERM -> checkpoint + exit 0 (ppo.py)
  echo '{"update": 1}' >> "$RUN/metrics.jsonl"; trap 'echo "stub: SIGTERM: stopping after this update"; exit 0' TERM
  echo "stub: stalling in session $n"; while :; do sleep 0.2; done ;;
esac
if [ -n "${STUB_FAIL_MU:-}" ] && [ "$mu" = "$STUB_FAIL_MU" ]; then echo "stub: failing every session to $mu"; exit 1; fi
if [ "${mu:-0}" -gt 0 ]; then new=$mu; else new=$((u + 100)); fi
python3 -I - "$RUN" "$u" "$new" "$kc" <<'PY'
import json, sys
run, u0, u1, kc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
with open(f"{run}/metrics.jsonl", "a") as f:
    for u in range(u0 + 1, u1 + 1):
        r = {"update": u, "env_steps": u * 1000, "wall_s": u * 10.0, "t_total_s": 10.0, "t_env_s": 5.0, "t_infer_s": 2.0,
             "t_update_s": 3.0, "fresh_progress_mean": 0.3 + u / 10000, "session": 1, "gpu_mem_peak_mb": 1000.0}
        if kc not in ("", "0"):
            r.update(kick_coef=float(kc), kick_kl=1.0 / u, kick_agree=0.5)
        f.write(json.dumps(r) + "\n")
with open(f"{run}/evals.jsonl", "a") as f:
    for u in range(u0 + 1, u1 + 1):
        if u % 100 == 0:
            f.write(json.dumps({"update": u, "seedset": "silent-a10-dev-v1", "mode": "greedy-off", "eval_at": True,
                                "progress_mean": 0.3 + u / 5000, "act_reached": {"1": 64, "2": 64}, "wins": 0,
                                "games": 128}) + "\n")
json.dump({"update": u1, "env_steps": u1 * 1000, "wall_s": u1 * 10.0, "state": "finished"}, open(f"{run}/status.json", "w"))
open(f"{run}/checkpoints/ckpt-{u1:07d}.pt", "w").write("x")
PY
echo "stub: trained to $new (this line ends like a trainer line: done)"
exit 0
EOF
cat > "$T/stub_ev.sh" <<'EOF'
#!/bin/bash
# stub evaluator: eval --out DIR ... --seedset S --checkpoint CK | compare A B --labels L --json J
cmd=$1; shift
echo "$cmd $*" >> "$STUB_EVCALLS"
if [ -n "${STUB_EVHANG:-}" ] && echo "$*" | grep -q -- "$STUB_EVHANG"; then while :; do sleep 0.2; done; fi
if [ "$cmd" = compare ]; then
  j=""; prev=""; for a in "$@"; do [ "$prev" = --json ] && j=$a; prev=$a; done
  echo '{"pairs": []}' > "$j"; echo "compare: done"; exit 0
fi
out=""; set_=""; ck=""; prev=""
for a in "$@"; do case "$prev" in --out) out=$a ;; --seedset) set_=$a ;; --checkpoint) ck=$a ;; esac; prev=$a; done
mkdir -p "$out"
python3 -I - "$out" "$set_" "$ck" <<'PY'
import json, sys
out, s, ck = sys.argv[1:4]
n = 16 if "ab" in s else 8
base = 0.45 if "teacher" in ck else 0.47
games = [{"seed": f"G{i}", "progress": base + 0.01 * (i % 3), "act": 2, "result": "loss", "cause": "BOSS"} for i in range(n)]
json.dump({"headline": {"games": n, "progress_mean": sum(g["progress"] for g in games) / n, "wins": 0},
           "games": games, "policy": ck}, open(f"{out}/report.json", "w"))
PY
echo "eval: done"
EOF

mkspec() {   # FILE DEADLINE_OFFSET_S [extra lines...]
  local f=$1 off=$2; shift 2
  {
    echo "BUNDLE=$T/bundle"; echo "RUN=$T/runs/k20-kick"; echo "TEACHER=$T/teacher/pinned-0013164.pt"
    echo "DEADLINE_EPOCH=$(( $(date +%s) + off ))"
    echo "KICK_COEF=1.0"; echo "KICK_VALUE_COEF=0.5"; echo "KICK_HOLD=40"; echo "KICK_ANNEAL=60"
    echo 'TAG=t'; echo 'TAIL_HOURS=0.3'; echo "TRAIN=\"bash $T/stub_train.sh\""; echo "EV=\"bash $T/stub_ev.sh\""
    echo "REPORT=$REPORT"; echo 'SYNC=0'; echo 'START_MARGIN_S=0'; echo 'RETRY_SLEEP=0'; echo 'RECONT_H=99'
    for x in "$@"; do echo "$x"; done
  } > "$f"
}
reset() { rm -rf "$T/runs" "$T/calls" "$T/evcalls"; mkdir -p "$T/runs" "$T/teacher"; echo x > "$T/teacher/pinned-0013164.pt"; }
export STUB_CALLS=$T/calls STUB_EVCALLS=$T/evcalls
call() { sed -n "${1}p" "$T/calls"; }
has() { echo "$1" | grep -q -- "$2"; }
hours_near() {   # LINE EXPECTED TOL: the line's mh= value is within TOL of EXPECTED
  local v; v=$(echo "$1" | sed 's/.*mh=\([0-9.]*\).*/\1/'); awk -v v="$v" -v e="$2" -v t="$3" 'BEGIN { exit !(v - e <= t && e - v <= t) }'
}
last_done() { tail -n 1 "$1" | grep -q ': done$'; }
only_last_done() { [ "$(grep -c ': done$' "$1")" = 1 ] && last_done "$1"; }

# ------------------------------------------------------------------------------------------------ 1 normal
echo "1 normal run"
reset; mkspec "$T/s1.env" 7200
bash "$CHAIN" "$T/s1.env" > "$T/log1" 2>&1; rc=$?
check "exit 0" [ $rc = 0 ]
check "7 sessions" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 7 ]
c=$(call 1); check "W1: mu 20 lr 3e-5 kick on" has "$c" "mu=20 lr=3e-5 .*teacher=$T/teacher/pinned-0013164.pt kc=1.0 kvc=0.5 kh=40 ka=60"
check "W1: --max-hours ~2.0 (time to the deadline)" hours_near "$c" 2.0 0.02
check "W1: compile default" has "$c" "compile=default"
c=$(call 2); check "W2: mu 60 lr 1e-4 kick on" has "$c" "mu=60 lr=1e-4 .*kc=1.0"
c=$(call 3); check "K: mu 100 lr 3e-4 kick on" has "$c" "mu=100 lr=3e-4 .*kc=1.0 kvc=0.5 kh=40 ka=60"
c=$(call 4); check "M: mu 0 lr 3e-4 kick off" has "$c" "mu=0 lr=3e-4 .*teacher=none kc=0 kvc=0 kh= ka="
check "M: --max-hours ~1.7 (deadline - tail)" hours_near "$c" 1.7 0.02
c=$(call 5); check "T1: lr 1.5e-4 kick off, --max-hours 0.1" has "$c" "mu=0 lr=1.5e-4 .*teacher=none kc=0"
check "T1: --max-hours 0.1" hours_near "$c" 0.1 0.001
c=$(call 6); check "T2: lr 7.5e-5 --max-hours 0.1" has "$c" "lr=7.5e-5 mh=0.100"
c=$(call 7); check "T3: lr 3e-5 --max-hours 0.1" has "$c" "lr=3e-5 mh=0.100"
check "no --compile off anywhere" not grep -q "compile=off" "$T/calls"
check "base flags reach the trainer (prefix K20)" grep -q "prefix=K20 run=k20-kick" "$T/calls"
check "4 evals + 2 compares" [ "$(grep -c '^eval' "$T/evcalls")$(grep -c '^compare' "$T/evcalls")" = 42 ]
check "student evals use the newest checkpoint (ckpt-0000500)" grep -q "student-ab512 .*ckpt-0000500.pt" "$T/evcalls"
check "teacher evals use TEACHER" grep -q "teacher-dev128 .*teacher/pinned-0013164.pt" "$T/evcalls"
check "evals greedy, breaker off, macros all" grep -q -- "--policy greedy --breaker off --macros all" "$T/evcalls"
check "compare teacher then student" grep -q "compare $T/runs/k20-kick/evals/final/teacher-ab512 $T/runs/k20-kick/evals/final/student-ab512 --labels teacher,student" "$T/evcalls"
check "summary.json written" [ -s "$T/runs/k20-kick/final/summary.json" ]
check "summary.md written" [ -s "$T/runs/k20-kick/final/summary.md" ]
check "report status complete" grep -q '"status": "complete"' "$T/runs/k20-kick/final/summary.json"
check "line.env copied into the run dir" [ -f "$T/runs/k20-kick/line.env" ]
check "chain log lines timestamped kick-t" [ "$(grep -vc '^[0-9-]* [0-9:]* kick-t: ' "$T/log1")" = 0 ]
check "last line is 'kick-t: done'" sh -c "tail -n 1 '$T/log1' | grep -q ' kick-t: done$'"
check "no other line ends in ': done'" only_last_done "$T/log1"
check "trainer / evaluator output kept out of the chain log" not grep -q "stub:\|eval: done" "$T/log1"
check "session 1 runs the pip install, later ones SKIP_INSTALL=1" \
  sh -c "call() { sed -n \"\$1p\" '$T/calls'; }; call 1 | grep -q 'si=0' && call 2 | grep -q 'si=1' && call 7 | grep -q 'si=1'"
echo "1b re-run of the same command"
bash "$CHAIN" "$T/s1.env" > "$T/log1b" 2>&1
check "re-run: W1 skipped (reached)" grep -q "W1: at update 500 (target 20)" "$T/log1b"
check "re-run: K skipped (reached)" grep -q "K: at update 500 (target 100)" "$T/log1b"
check "re-run: no new W/K session" not sed -n '8,$p' "$T/calls" | grep -q "kc=1.0"
check "re-run: M and T continue in their windows (4 sessions)" [ "$(sed -n '8,$p' "$T/calls" | wc -l | tr -d ' ')" = 4 ]
check "re-run: teacher evals not redone (reports exist)" [ "$(grep -c '^eval .*teacher-' "$T/evcalls")" = 2 ]
check "re-run: student evals redone on the newer checkpoint" grep -q "newest checkpoint changed" "$T/log1b"
check "re-run: ends with ': done' once" only_last_done "$T/log1b"

# ------------------------------------------------------------------------------------------------ 2 past deadline
echo "2 deadline in the past"
reset; mkspec "$T/s2.env" -60
mkdir -p "$T/runs/k20-kick/checkpoints"
echo x > "$T/runs/k20-kick/checkpoints/ckpt-0000050.pt"; echo x > "$T/runs/k20-kick/checkpoints/pinned-0000100.pt"
echo x > "$T/runs/k20-kick/checkpoints/ckpt-0000090.pt"
bash "$CHAIN" "$T/s2.env" > "$T/log2" 2>&1
check "no trainer session" [ ! -f "$T/calls" ]
check "W1 skipped for lack of time" grep -q "W1: .* left in its window .*skipped" "$T/log2"
check "deadline -> final stage" grep -q "deadline reached during the warm-up: final stage" "$T/log2"
check "student = newest by update (pinned-0000100)" grep -q "student-ab512 .*pinned-0000100.pt" "$T/evcalls"
check "ends with 'kick-t: done', once" only_last_done "$T/log2"

# ------------------------------------------------------------------------------------------------ 3 one failure
echo "3 one plain failure in W1"
reset; mkspec "$T/s3.env" 7200
STUB_FAIL="1" bash "$CHAIN" "$T/s3.env" > "$T/log3" 2>&1
check "8 sessions (W1 twice)" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 8 ]
c=$(call 2); check "W1 retry: same target, compile unchanged" has "$c" "mu=20 lr=3e-5 .*compile=default"
check "not compile-related logged" grep -q "W1: the failure does not look compile-related: retrying with compile unchanged" "$T/log3"
check "no --compile off anywhere" not grep -q "compile=off" "$T/calls"
check "failure logged with rc" grep -q "W1: trainer failed (rc 1, failure 1 in a row)" "$T/log3"
check "ends with ': done', once" only_last_done "$T/log3"
echo "3b one compile-related failure in W1"
reset; mkspec "$T/s3b.env" 7200
STUB_CFAIL="1" bash "$CHAIN" "$T/s3b.env" > "$T/log3b" 2>&1
c=$(call 2); check "W1 retry: --compile off as the last flag" has "$c" "mu=20 lr=3e-5 .*compile=off .*last=\[--compile off\]"
check "compile-related logged" grep -q "W1: the failure looks compile-related" "$T/log3b"
c=$(call 3); check "W2 (next phase): compile back to default" has "$c" "mu=60 .*compile=default"
check "ends with ': done', once" only_last_done "$T/log3b"

# ------------------------------------------------------------------------------------------------ 4 three strikes
echo "4 three failures in a row in K"
reset; mkspec "$T/s4.env" 7200
STUB_FAIL_MU=100 bash "$CHAIN" "$T/s4.env" > "$T/log4" 2>&1
check "5 sessions (W1 W2 K K K)" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 5 ]
check "K session 3 (after the second failure) with --compile off" [ "$(grep -c 'mu=100 .*compile=off' "$T/calls")" = 1 ]
check "no M / T session" not grep -q "mu=0 " "$T/calls"
check "K left after 3 failures" grep -q "K: 3 failures in a row: leaving the phase" "$T/log4"
check "final stage ran (student at u60)" grep -q "student-ab512 .*ckpt-0000060.pt" "$T/evcalls"
check "ends with 'kick-t: done', once" only_last_done "$T/log4"

# ------------------------------------------------------------------------------------------------ 5 watchdog
echo "5 stall watchdog"
reset; mkspec "$T/s5.env" 7200 WD_FIRST_S=2 WD_STALL_S=2 WD_POLL=1 WD_GRACE=1
STUB_HANG="1" bash "$CHAIN" "$T/s5.env" > "$T/log5" 2>&1
check "watchdog fired" grep -q "watchdog: .*metrics.jsonl has not grown for 2 s" "$T/log5"
check "counted as a failure, retry with --compile off" has "$(call 2)" "mu=20 .*compile=off"
check "no stub trainer left running" no_stub
check "ends with ': done', once" only_last_done "$T/log5"
echo "5b watchdog stop of a trainer that exits 0 on SIGTERM"
reset; mkspec "$T/s5b.env" 7200 WD_FIRST_S=2 WD_STALL_S=2 WD_POLL=1 WD_GRACE=1
STUB_HANG_GRACE="1" bash "$CHAIN" "$T/s5b.env" > "$T/log5b" 2>&1
check "the stub exited 0 on SIGTERM" grep -q "stub: SIGTERM: stopping after this update" "$T/runs/k20-kick.sessions.log"
check "counted as a failure (rc 124)" grep -q "W1: trainer failed (rc 124, failure 1 in a row)" "$T/log5b"
check "first row was seen: compile unchanged on the retry" has "$(call 2)" "mu=20 .*compile=default"
check "W1 retried (8 sessions in all)" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 8 ]
check "no stub trainer left running" no_stub
check "ends with ': done', once" only_last_done "$T/log5b"

# ------------------------------------------------------------------------------------------------ 6 smoke
echo "6 smoke mode"
reset; mkspec "$T/s6.env" 7200
bash "$CHAIN" "$T/s6.env" --smoke off > "$T/log6" 2>&1
check "one session" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 1 ]
c=$(call 1); check "smoke: mu 12, kick on, prefix K20S, run -smoke, --compile off last" \
  has "$c" "mu=12 lr=3e-4 mh=1 compile=off .*kc=1.0 .*prefix=K20S run=k20-kick-smoke last=\[--compile off\]"
check "smoke summary printed" grep -q "smoke .*k20-kick-smoke: 12 metrics rows" "$T/log6"
check "no evals in smoke" [ ! -f "$T/evcalls" ]
check "the main run dir untouched" [ ! -d "$T/runs/k20-kick/checkpoints" ]

# ------------------------------------------------------------------------------------------------ 7 SIGTERM
echo "7 chain killed mid-session"
reset; mkspec "$T/s7.env" 7200
STUB_HANG="1" bash "$CHAIN" "$T/s7.env" > "$T/log7" 2>&1 &
cp=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -f "$T/runs/k20-kick.trainer.pid" ] && break; sleep 0.5; done
sleep 1; kill -TERM $cp; wait $cp 2>/dev/null
sleep 1
check "trainer stopped" no_stub
check "last line 'chain exited abnormally (rc 143): done'" sh -c "tail -n 1 '$T/log7' | grep -q 'kick-t: chain exited abnormally (rc 143): done$'"
check "ends with ': done', once" only_last_done "$T/log7"

# ------------------------------------------------------------------------------------------------ 8 M rc 0 early
echo "8 M sessions that end early with rc 0"
reset; mkspec "$T/s8.env" 7200 RECONT_H=0.25 SESSION_MAX=3
bash "$CHAIN" "$T/s8.env" > "$T/log8" 2>&1
check "M ran 3 sessions (SESSION_MAX)" [ "$(grep -c 'mu=0 lr=3e-4' "$T/calls")" = 3 ]
check "rc 0 with window left -> next session" grep -q "M: session ended with rc 0 at update .* h are left in its window: next session" "$T/log8"
check "M left after SESSION_MAX, on to the tail" grep -q "M left early: going on to the tail" "$T/log8"
check "T1..T3 ran (one session each: window < RECONT_H)" [ "$(grep -c 'mu=0 lr=1.5e-4\|mu=0 lr=7.5e-5\|mu=0 lr=3e-5' "$T/calls")" = 3 ]
check "ends with 'kick-t: done', once" only_last_done "$T/log8"

# ------------------------------------------------------------------------------------------------ 9 pip failures
echo "9 pip failures before the trainer starts"
reset; mkspec "$T/s9.env" 7200 RETRY_SLEEP= 'RETRY_SLEEPS="1 2 9"'
STUB_PIPFAIL="1 2" bash "$CHAIN" "$T/s9.env" > "$T/log9" 2>&1
check "first pause 1 s, second 2 s" sh -c "grep -q 'W1: retry in 1 s' '$T/log9' && grep -q 'W1: retry in 2 s' '$T/log9'"
check "first failure: compile unchanged" has "$(call 2)" "mu=20 .*compile=default"
check "second failure: compile off" grep -q "W1: second failure in a row: --compile off" "$T/log9"
check "W1 session 3 with --compile off" has "$(call 3)" "mu=20 .*compile=off"
check "SKIP_INSTALL=0 until a session got past the install, then 1" \
  sh -c "sed -n 3p '$T/calls' | grep -q si=0 && sed -n 4p '$T/calls' | grep -q si=1"
check "training went on (9 sessions: W1 x3, W2, K, M, T1-T3)" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 9 ]
check "ends with 'kick-t: done', once" only_last_done "$T/log9"

# ------------------------------------------------------------------------------------------------ 10 eval timeout
echo "10 hanging final eval"
if command -v timeout > /dev/null 2>&1; then
  reset; mkspec "$T/s10.env" -60 EV_AB_S=3
  mkdir -p "$T/runs/k20-kick/checkpoints"; echo x > "$T/runs/k20-kick/checkpoints/ckpt-0000050.pt"
  f0=$FAIL
  STUB_EVHANG="student-ab512" bash "$CHAIN" "$T/s10.env" > "$T/log10" 2>&1
  check "student ab-512 timed out" grep -q "eval .*student-ab512 timed out after 3 s" "$T/log10"
  check "the other evals ran" [ -f "$T/runs/k20-kick/evals/final/student-dev128/report.json" ]
  check "report still written" [ -s "$T/runs/k20-kick/final/summary.md" ]
  check "ends with 'kick-t: done', once" only_last_done "$T/log10"
  check "no stub evaluator left" not sh -c 'pgrep -f "[s]tub_ev.sh" > /dev/null'
  [ $FAIL -gt $f0 ] && { echo "  --- log10 (tail)"; { tail -n 12 "$T/log10"; tail -n 5 "$T/runs/k20-kick.final.log"; } | sed "s/^/    | /"; }
else
  echo "  skip (no timeout command here; runs on Linux)"
fi

# ------------------------------------------------------------------------------------------------ 11 bucket on
echo "11 bucket on: markers, FAIL lines, ABORTED"
mkdir -p "$T/sts"
cat > "$T/sts/gcs_sync.py" <<'EOF2'
import os, sys, time
if "--once" in sys.argv:
    c = os.environ["STUB_SYNCCOUNT"]
    n = int(open(c).read()) + 1 if os.path.exists(c) else 1
    open(c, "w").write(str(n))
    print("2026-11-11 00:00:00 FAIL evals/final/x: boom" if n == 1 else "2026-11-11 00:00:00 up evals/final/x", flush=True)
    sys.exit(0)
while True:
    time.sleep(0.5)
EOF2
cat > "$T/stub_up.sh" <<'EOF2'
#!/bin/bash
echo "$*" >> "$STUB_UPCALLS"
EOF2
export STUB_UPCALLS=$T/upcalls STUB_SYNCCOUNT=$T/synccount
kill_sync() { local p; p=$(cat "$T/runs/k20-kick.gcs_sync.pid" 2>/dev/null) && kill "$p" 2>/dev/null; rm -f "$T/runs/k20-kick.gcs_sync.pid"; }
reset; rm -f "$T/upcalls" "$T/synccount"
mkspec "$T/s11.env" -60 SYNC=1 "STS=$T/sts" "UPLOAD=\"bash $T/stub_up.sh\""
mkdir -p "$T/runs/k20-kick/checkpoints"; echo x > "$T/runs/k20-kick/checkpoints/ckpt-0000050.pt"
bash "$CHAIN" "$T/s11.env" > "$T/log11" 2>&1; kill_sync
check "markers cleared first" sh -c "head -n 1 '$T/upcalls' | grep -q -- '--clear-markers'"
check "FAIL line -> attempt 1 failed" grep -q "upload attempt 1 failed (gcs_sync rc 0, 1 FAIL lines" "$T/log11"
check "attempt 2 ok, DONE uploaded" grep -q "uploaded runs/k20-kick/final/DONE (all uploads ok: 1)" "$T/log11"
check "final + line.env uploaded" grep -q -- "--run $T/runs/k20-kick final line.env" "$T/upcalls"
check "ends with 'kick-t: done', once" only_last_done "$T/log11"
echo "11b SIGTERM with the bucket on"
reset; rm -f "$T/upcalls"
mkspec "$T/s11b.env" 7200 SYNC=1 "STS=$T/sts" "UPLOAD=\"bash $T/stub_up.sh\""
STUB_HANG="1" bash "$CHAIN" "$T/s11b.env" > "$T/log11b" 2>&1 &
cp=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -f "$T/runs/k20-kick.trainer.pid" ] && break; sleep 0.5; done
sleep 1; kill -TERM $cp; wait $cp 2>/dev/null; kill_sync
check "final/ABORTED written with the reason" grep -q "chain exited abnormally (rc 143)" "$T/runs/k20-kick/final/ABORTED"
check "final uploaded on the abnormal exit" sh -c "tail -n 1 '$T/upcalls' | grep -q -- 'final line.env'"
check "logged" grep -q "uploaded final/ABORTED" "$T/log11b"
check "trainer stopped" no_stub
check "ends with 'chain exited abnormally (rc 143): done', once" only_last_done "$T/log11b"
mkspec "$T/s11c.env" -60 SYNC=1 "STS=$T/sts" "UPLOAD=\"bash $T/stub_up.sh\""
bash "$CHAIN" "$T/s11c.env" > "$T/log11c" 2>&1; kill_sync
check "re-run: no local ABORTED left" [ ! -f "$T/runs/k20-kick/final/ABORTED" ]
check "re-run: ends with 'kick-t: done'" only_last_done "$T/log11c"

# ------------------------------------------------------------------------------------------------ 12 deadline format
echo "12 DEADLINE_EPOCH format"
reset; mkspec "$T/s12.env" -60
sed -i.bak 's/^DEADLINE_EPOCH=\([0-9]*\)$/DEADLINE_EPOCH=\1.5/' "$T/s12.env"
bash "$CHAIN" "$T/s12.env" > "$T/log12" 2>&1
check "fractional deadline: no arithmetic error, final stage, done" \
  sh -c "! grep -q 'abnormally\|syntax error' '$T/log12' && grep -q 'deadline reached during the warm-up' '$T/log12'"
check "fractional deadline: ends with 'kick-t: done'" only_last_done "$T/log12"
reset; mkspec "$T/s12b.env" 7200 DEADLINE_EPOCH=tomorrow
bash "$CHAIN" "$T/s12b.env" > "$T/log12b" 2>&1; rc=$?
check "garbage deadline: exit 2, one ': done' line" sh -c "[ $rc = 2 ] && grep -q 'is not a UNIX time: done' '$T/log12b'"
check "garbage deadline: no session" [ ! -f "$T/calls" ]

# ------------------------------------------------------------------------------------------------ 13 smoke launch
echo "13 smoke launch command vs pgrep"
if ! command -v setsid > /dev/null 2>&1; then echo "  skip (no setsid here; runs on Linux, where the pgrep trap exists)"; else
V=$T/vm; mkdir -p "$V/kick" "$V/runs"; echo "X=1" > "$V/line.env"
printf '#!/bin/bash\nsleep 3\n' > "$V/kick/kick_chain.sh"
cmd=$(KICK_VM=$V bash "$HERE/kick_provision.sh" print-remote smoke default)
o1=$(bash -c "$cmd" 2>&1)
check "first launch: started (no self-match)" has "$o1" "smoke started"
sleep 0.5
o2=$(bash -c "$cmd" 2>&1)
check "second launch while one runs: refused" has "$o2" "CHAIN-OR-SMOKE-RUNNING"
for _ in 1 2 3 4 5 6 7 8; do pgrep -f "[k]ick/kick_chain[.]sh line.env --smoke" > /dev/null 2>&1 || break; sleep 1; done
check "the stand-in smoke ended" not sh -c 'pgrep -f "[k]ick/kick_chain[.]sh line.env --smoke" > /dev/null'
fi

echo
echo "--- chain log of scenario 1 ---"; cat "$T/log1"
echo
echo "passed $PASS, failed $FAIL"
[ $FAIL = 0 ]

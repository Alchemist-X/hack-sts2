#!/bin/bash
# test_kick_chain.sh — pure-bash stub test of kick_chain.sh (no torch, no GPU, no bucket; runs on the Mac or anywhere
# with bash >= 3.2 and python3). Stand-ins: TRAIN = a stub trainer that records its flags and fakes status.json /
# metrics.jsonl / checkpoints; EV = a stub evaluator that writes report.json files; SYNC=0. The real kick_report.py
# runs on the stub output. Scenarios:
#   1 normal: phase order W1 W2 K M T1 T2 T3 with each session's --lr / --max-updates / --max-hours / kick flags,
#     the final evals + compares + report, last line "kick-t: done" and no other line ending in ": done";
#     a re-run skips W and K (reached) and still ends with ": done"
#   2 DEADLINE_EPOCH in the past: no trainer session at all, straight to the final stage (newest checkpoint by update)
#   3 one failure in W1: the retry adds --compile off (last flag) for the rest of W1 only
#   4 three failures in a row in K: K is left after 3 sessions, no M / T, final stage, ": done"
#   5 stall watchdog: a trainer that never writes metrics is killed after WD_FIRST_S; the retry runs with --compile off
#   6 smoke mode: one session to --max-updates 12 in <RUN>-smoke with prefix K20S and --compile off last
#   7 the chain killed with SIGTERM mid-session: the trainer is stopped and the last line still ends in ": done"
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
echo "S$n mu=$mu lr=$lr mh=$mh compile=$comp teacher=$teacher kc=$kc kvc=$kvc kh=$kh ka=$ka prefix=$pre run=${RUN##*/} last=[$last]" >> "$STUB_CALLS"
mkdir -p "$RUN/checkpoints"
u=$(python3 -I -c 'import json,sys
try: print(int(json.load(open(sys.argv[1]))["update"]))
except Exception: print(0)' "$RUN/status.json")
case " ${STUB_FAIL:-} " in *" $n "*) echo "stub: injected failure in session $n"; exit 1 ;; esac
case " ${STUB_HANG:-} " in *" $n "*) echo "stub: hanging in session $n"; while :; do sleep 0.2; done ;; esac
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
    echo "REPORT=$REPORT"; echo 'SYNC=0'; echo 'START_MARGIN_S=0'; echo 'RETRY_SLEEP=0'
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
echo "3 one failure in W1"
reset; mkspec "$T/s3.env" 7200
STUB_FAIL="1" bash "$CHAIN" "$T/s3.env" > "$T/log3" 2>&1
check "8 sessions (W1 twice)" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 8 ]
c=$(call 2); check "W1 retry: same target, --compile off as the last flag" has "$c" "mu=20 lr=3e-5 .*compile=off .*last=\[--compile off\]"
c=$(call 3); check "W2 (next phase): compile back to default" has "$c" "mu=60 .*compile=default"
check "failure logged with rc" grep -q "W1: trainer failed (rc 1, failure 1 in a row)" "$T/log3"
check "ends with ': done', once" only_last_done "$T/log3"

# ------------------------------------------------------------------------------------------------ 4 three strikes
echo "4 three failures in a row in K"
reset; mkspec "$T/s4.env" 7200
STUB_FAIL_MU=100 bash "$CHAIN" "$T/s4.env" > "$T/log4" 2>&1
check "5 sessions (W1 W2 K K K)" [ "$(wc -l < "$T/calls" | tr -d ' ')" = 5 ]
check "K sessions 2 and 3 with --compile off" [ "$(grep -c 'mu=100 .*compile=off' "$T/calls")" = 2 ]
check "no M / T session" not grep -q "mu=0 " "$T/calls"
check "K left after 3 failures" grep -q "K: 3 failures in a row: leaving the training" "$T/log4"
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

echo
echo "--- chain log of scenario 1 ---"; cat "$T/log1"
echo
echo "passed $PASS, failed $FAIL"
[ $FAIL = 0 ]

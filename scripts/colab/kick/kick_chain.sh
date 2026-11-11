#!/bin/bash
# kick_chain.sh LINE_ENV [--smoke off|default]   (runs ON the Colab VM; README.md in this directory)
#
# The unattended chain of ONE Colab A100 runtime for the teacher-guided ("kickstart") run: a fresh student model trains
# with an extra loss towards a frozen teacher's action distribution and value (the kick flags), the kick is annealed
# to zero, then plain PPO runs until DEADLINE_EPOCH, then the final evaluation (student and teacher, paired, on ab-512
# and dev-128), the report (kick_report.py) and the upload of the results to the bucket.
#
# Phases (each trainer session: `bash BUNDLE/run_train.sh RUN 12 2048 BASE PHASE-FLAGS --max-hours H [EXTRA]`;
# run_train.sh passes --resume auto, so the first session starts a fresh run and every later one resumes):
#   W  warm-up: one session per WARMUP pair U:LR with --max-updates U --lr LR, kick on
#   K  imitation: --max-updates KICK_HOLD+KICK_ANNEAL --lr LR_MAIN, kick on
#   M  main: kick off (--kick-coef 0 --kick-value-coef 0 --teacher none), --max-updates 0 (= no update target: it
#      clears the target the resumed checkpoint carries), --lr LR_MAIN, until DEADLINE_EPOCH - TAIL_HOURS
#   T  tail: one session per rate in TAIL_LRS, kick off, --max-updates 0, each at most TAIL_HOURS / n hours
# Time: every session's --max-hours is the time left to the end of its window minus START_MARGIN_S (run_train.sh's pip
# install / sts2vec check happen outside the trainer's clock), and never more than the time left to DEADLINE_EPOCH.
# The windows are anchored to the deadline (M ends at DEADLINE - TAIL_HOURS, tail session j at DEADLINE - TAIL_HOURS +
# j x TAIL_HOURS/n), so a re-run, a retry or a late phase never pushes training past the deadline; a session whose
# window has less than MIN_H hours left is skipped (the trainer reads --max-hours 0 as "no limit", so 0 is never sent).
# W and K are skipped once status.json's update count reached their target; when the deadline arrives during W or K the
# chain goes straight to the final stage.
#
# Failures: a session that exits non-zero is retried; after the first failure of a phase the rest of that phase runs
# with --compile off (when compile was on; appended after EXTRA so it wins); 3 consecutive failures in a phase leave the
# training and go to the final stage; at most SESSION_MAX sessions per phase. A stall watchdog kills the trainer (by
# the PID this script records; its own process group when setsid exists) when RUN/metrics.jsonl has not grown for
# WD_STALL_S (45 min) during a session, WD_FIRST_S (60 min) before the session's first row (cold torch.compile).
#
# Final stage (every path, also after a past deadline): the newest checkpoint by update number (ckpt-N / pinned-N)
# is evaluated greedy (breaker off, macros all) on ab-512 and dev-128, and so is TEACHER, into
# RUN/evals/final/{student,teacher}-{ab512,dev128} (skipped when report.json exists, an interrupted one is redone; the
# student dirs are redone when the newest checkpoint changed), `sts2train compare` teacher vs student per set
# (RUN/evals/final/compare-{ab512,dev128}.{txt,json}), then `python3 -I REPORT RUN --out RUN/final`. The bucket gets
# everything through one final `gcs_sync.py --once` pass (evals/**) and kick_upload.py (final/**, line.env), then the
# empty object runs/<run>/final/DONE. The last line is "kick-<TAG>: done".
#
# Log: timestamped "YYYY-MM-DD HH:MM:SS kick-<TAG>: ..." lines on stdout (the launcher redirects them to
# <RUN>.chain.log). EVERY terminal path ends with a line ending in ": done" (the Tokyo keepalive stops the runtime when
# the log's last line ends that way) and no earlier line does: trainer and evaluator output goes to <RUN>.sessions.log /
# <RUN>.final.log, and a message of this script that would end in ": done" gets a trailing ".".
#
# --smoke off|default: a short separate run <RUN>-smoke (wiped first) with the same flags, kick on, --max-updates 12,
# --seed-stream-prefix <PREFIX>S, --compile as given, in the foreground (timeout SMOKE_TIMEOUT_S), then
# kick_smoke_summary.py. No bucket sync, no final stage; leaves no process behind.
#
# LINE_ENV (KEY=VALUE lines, sourced; copied to RUN/line.env): BUNDLE RUN TEACHER DEADLINE_EPOCH KICK_COEF
# KICK_VALUE_COEF KICK_HOLD KICK_ANNEAL (required); LR_MAIN (3e-4) WARMUP ("20:3e-5 60:1e-4") TAIL_HOURS (3.0)
# TAIL_LRS ("1.5e-4 7.5e-5 3e-5") TAG (k20) REPORT (kick_report.py next to this script) EXTRA (extra trainer flags,
# appended last) MODEL (the model-size flags, default "--d-model 384 --state-dim 768 --depth 8 --heads 8 --ff-mult 4")
# PREFIX (K20) STS (/content/sts2) BUCKET; stand-ins for tests: TRAIN EV UPLOAD, SYNC=0 (no bucket at all); timing
# knobs START_MARGIN_S (300) MIN_H (0.05) WD_STALL_S (2700) WD_FIRST_S (3600) WD_POLL (60) WD_GRACE (60) RETRY_SLEEP
# (30) SESSION_MAX (8) SMOKE_TIMEOUT_S (3600).
set -u
SPEC=${1:-}; SMOKE=""
if [ "${2:-}" = --smoke ]; then SMOKE=${3:-default}; fi
TAG=k20; FINISHED=0
log() {   # a message of this script; never ends in ": done" (reserved for the last line)
  local m="$*"; case "$m" in *": done") m="$m." ;; esac
  echo "$(date -u '+%F %T') kick-$TAG: $m"
}
finish() {   # the one terminal line: "kick-TAG: done" or "kick-TAG: <reason>: done"
  FINISHED=1
  if [ -n "${1:-}" ]; then echo "$(date -u '+%F %T') kick-$TAG: $1: done"; else echo "$(date -u '+%F %T') kick-$TAG: done"; fi
}
if [ -z "$SPEC" ] || [ ! -f "$SPEC" ]; then
  finish "usage: kick_chain.sh LINE_ENV [--smoke off|default] (no spec file '$SPEC')"; exit 2
fi

# ------------------------------------------------------------------------------------------------ spec + defaults
LR_MAIN=3e-4; WARMUP="20:3e-5 60:1e-4"; TAIL_HOURS=3.0; TAIL_LRS="1.5e-4 7.5e-5 3e-5"; EXTRA=""; PREFIX=K20
MODEL="--d-model 384 --state-dim 768 --depth 8 --heads 8 --ff-mult 4"
STS=/content/sts2; BUCKET=gomoku-zero-20260816-ai-sts2train; SYNC=1
START_MARGIN_S=300; MIN_H=0.05; WD_STALL_S=2700; WD_FIRST_S=3600; WD_POLL=60; WD_GRACE=60; RETRY_SLEEP=30
SESSION_MAX=8; SMOKE_TIMEOUT_S=3600
DEV=silent-a10-dev-v1; AB=silent-a10-ab-v1
BUNDLE=""; RUN=""; TEACHER=""; DEADLINE_EPOCH=""; KICK_COEF=""; KICK_VALUE_COEF=""; KICK_HOLD=""; KICK_ANNEAL=""
TRAIN=""; EV=""; UPLOAD=""; REPORT=""
# shellcheck disable=SC1090
. "$SPEC"
TAG=${TAG:-k20}
missing=""
for k in BUNDLE RUN TEACHER DEADLINE_EPOCH KICK_COEF KICK_VALUE_COEF KICK_HOLD KICK_ANNEAL; do
  eval "v=\${$k:-}"; [ -n "$v" ] || missing="$missing $k"
done
[ -z "$missing" ] || { finish "spec $SPEC lacks$missing"; exit 2; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EV_DEFAULT="python3 -m sts2train.cli"
TRAIN=${TRAIN:-"bash $BUNDLE/run_train.sh"}; EV=${EV:-$EV_DEFAULT}
UPLOAD=${UPLOAD:-"python3 $HERE/kick_upload.py"}; REPORT=${REPORT:-$HERE/kick_report.py}
RUN=${RUN%/}

if [ -n "$SMOKE" ]; then
  case "$SMOKE" in off|default) ;; *) finish "--smoke takes off or default, not '$SMOKE'"; exit 2 ;; esac
  RUN=$RUN-smoke; PREFIX=${PREFIX}S; SYNC=0; TAG=$TAG-smoke
fi

# the recipe (one array; MODEL / PREFIX come from the spec, EXTRA is appended last in every session)
# shellcheck disable=SC2206
BASE=(--start-mode stream --seed-stream-prefix "$PREFIX" --env-seed 1 --init-seed 1 --sample-seed 1
      --characters SILENT --ascension 10 --start-saves none --harvest off
      --objective protocol --win-bonus 1.0 --acq-shaping --acq-deck-coef 0.003 --acq-relic-coef 0.01
      --acq-upgrade-coef 0.012 --boss-hp-bonus 0.1 --boss-hp-min-act 2
      $MODEL --deck-counts --aux-heads --aux-coef 0.1
      --rollout 64 --epochs 1 --minibatch 4096 --gamma 1.0 --lam 0.99 --clip 0.2 --vf-coef 0.5
      --ent-coef 0.005 --max-grad-norm 0.5 --max-rows 64 --step-cap 3000 --floor-step-cap 80
      --device cuda --amp --compile default
      --no-best --eval-every 0 --eval-at-seedset "$DEV" --eval-at-modes greedy-off --eval-at-every 100 --pin-every 100
      --loop-breaker on --ckpt-every 50 --ckpt-every-min 20 --keep-ckpts 6 --log-every 1
      --cycle-cost 0.01 --macros all --overlap off)
KICK_ON=(--teacher "$TEACHER" --kick-coef "$KICK_COEF" --kick-value-coef "$KICK_VALUE_COEF"
         --kick-hold-updates "$KICK_HOLD" --kick-anneal-updates "$KICK_ANNEAL")
KICK_OFF=(--kick-coef 0 --kick-value-coef 0 --teacher none)
# shellcheck disable=SC2206
EXTRA_A=($EXTRA)

SLOG=$RUN.sessions.log; FLOG=$RUN.final.log; PIDF=$RUN.trainer.pid; SYNCPIDF=$RUN.gcs_sync.pid
# the trainer runs in its own session / process group (kill_tree reaches torch's compile workers too). The chain is
# never a process-group leader (it runs under kick_go.sh), so setsid does not fork and $! is the trainer's PID = PGID;
# -w keeps setsid waiting should it fork anyway.
SETSID=""; if command -v setsid > /dev/null 2>&1 && setsid -w true 2>/dev/null; then SETSID="setsid -w"; fi
WD_PID=""
now() { date +%s; }
hours_until() { awk -v e="$1" -v n="$(now)" -v m="$START_MARGIN_S" 'BEGIN { printf "%.3f", (e - n - m) / 3600 }'; }
fmin() { awk -v a="$1" -v b="$2" 'BEGIN { print (a + 0 < b + 0) ? a : b }'; }
ge() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a + 0 >= b + 0) }'; }
fsize() { if [ -f "$1" ]; then wc -c < "$1" | tr -d ' '; else echo 0; fi; }
status_update() {   # status.json's update count (0 when absent)
  python3 -I - "$RUN/status.json" <<'PY'
import json, sys
try:
    print(int(json.load(open(sys.argv[1])).get("update") or 0))
except Exception:
    print(0)
PY
}
reached() { [ "$(status_update)" -ge "$1" ]; }   # N: status.json update >= N (reached() of w3m_line.sh)
compile_on() {   # the effective --compile of BASE + EXTRA (the last one wins) is not "off"
  local v=default prev="" a
  for a in "${BASE[@]}" ${EXTRA_A[@]+"${EXTRA_A[@]}"}; do [ "$prev" = --compile ] && v=$a; prev=$a; done
  [ "$v" != off ]
}
kill_tree() {   # PID SIGNAL: the trainer's process group when it was started with setsid, else the PID and its children
  if [ -n "$SETSID" ] && kill "-$2" -- "-$1" 2>/dev/null; then return 0; fi
  pkill "-$2" -P "$1" 2>/dev/null; kill "-$2" "$1" 2>/dev/null
}
stop_trainer() {   # the recorded trainer, if alive (EXIT trap)
  local p; p=$(cat "$PIDF" 2>/dev/null) || return 0
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 0
  log "stopping trainer pid $p"; kill_tree "$p" TERM; sleep 5; kill -0 "$p" 2>/dev/null && kill_tree "$p" KILL
  rm -f "$PIDF"
}
on_exit() {
  local rc=$?
  [ "$FINISHED" = 1 ] && return
  [ -n "$WD_PID" ] && kill "$WD_PID" 2>/dev/null
  stop_trainer
  finish "chain exited abnormally (rc $rc)"
}
trap on_exit EXIT
trap 'exit 143' TERM INT HUP

if [ -n "$SMOKE" ]; then rm -rf "$RUN" "$SLOG"; fi
mkdir -p "$RUN"
cp "$SPEC" "$RUN/line.env" 2>/dev/null || true
export STS2VEC_AOT_LIB="$BUNDLE/lib/Sts2Sim.Vec.so" STS2VEC_SEEDSETS="$BUNDLE/seedsets"

# ------------------------------------------------------------------------------------------------ watchdog
watchdog() {   # PID: kill the trainer when metrics.jsonl stops growing (WD_FIRST_S before the session's first row)
  local pid=$1 m="$RUN/metrics.jsonl" s0 s last t_last seen=0 lim
  s0=$(fsize "$m"); last=$s0; t_last=$(now)
  while kill -0 "$pid" 2>/dev/null; do
    sleep "$WD_POLL"
    s=$(fsize "$m")
    if [ "$s" != "$last" ]; then last=$s; t_last=$(now); [ "$s" -gt "$s0" ] && seen=1; fi
    lim=$WD_FIRST_S; [ $seen = 1 ] && lim=$WD_STALL_S
    if [ $(( $(now) - t_last )) -ge "$lim" ]; then
      log "watchdog: $m has not grown for $lim s (first row of the session seen: $seen): killing trainer pid $pid"
      kill_tree "$pid" TERM; sleep "$WD_GRACE"
      if kill -0 "$pid" 2>/dev/null; then log "watchdog: pid $pid alive after $WD_GRACE s: SIGKILL"; kill_tree "$pid" KILL; fi
      return 0
    fi
  done
}

# ------------------------------------------------------------------------------------------------ one session
PH_COMPILE_OFF=0; PH_CAP_H=""   # PH_CAP_H: a further per-session cap in hours (the tail sessions' share)
run_session() {   # CAP_H PHASE-FLAGS...: one trainer session (background + watchdog); returns its exit code
  local cap=$1; shift
  local args=("${BASE[@]}" "$@" --max-hours "$cap" ${EXTRA_A[@]+"${EXTRA_A[@]}"})
  [ "$PH_COMPILE_OFF" = 1 ] && args+=(--compile off)
  echo "=== $(date -u '+%F %T') session: $TRAIN $RUN 12 2048 ${args[*]}" >> "$SLOG"
  # shellcheck disable=SC2086
  $SETSID $TRAIN "$RUN" 12 2048 "${args[@]}" >> "$SLOG" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$PIDF"
  watchdog "$pid" &
  WD_PID=$!
  wait "$pid"; local rc=$?
  kill "$WD_PID" 2>/dev/null; pkill -P "$WD_PID" 2>/dev/null; wait "$WD_PID" 2>/dev/null; WD_PID=""
  rm -f "$PIDF"
  return $rc
}

# ------------------------------------------------------------------------------------------------ one phase
run_phase() {   # NAME TARGET_UPDATE(0 = none) WINDOW_END_EPOCH PHASE-FLAGS...
  # returns 0 (target reached / session ended normally), 2 (window over: skipped), 3 (3 failures in a row or
  # SESSION_MAX sessions: leave the training)
  local name=$1 target=$2 end=$3; shift 3
  local fails=0 n=0 cap rc
  PH_COMPILE_OFF=0
  while :; do
    if [ "$target" -gt 0 ] && reached "$target"; then log "$name: at update $(status_update) (target $target)"; return 0; fi
    cap=$(fmin "$(hours_until "$end")" "$(hours_until "$DEADLINE_EPOCH")")
    [ -n "$PH_CAP_H" ] && cap=$(fmin "$cap" "$PH_CAP_H")
    if ! ge "$cap" "$MIN_H"; then
      log "$name: $cap h left in its window (< $MIN_H h): skipped at update $(status_update)"; return 2
    fi
    n=$((n + 1))
    if [ $n -gt "$SESSION_MAX" ]; then log "$name: $SESSION_MAX sessions without finishing: leaving the training"; return 3; fi
    log "$name: session $n from update $(status_update): --max-hours $cap $* (compile off: $PH_COMPILE_OFF)"
    run_session "$cap" "$@"; rc=$?
    if [ $rc -eq 0 ]; then
      fails=0
      [ "$target" -gt 0 ] && continue
      log "$name: session ended normally at update $(status_update)"; return 0
    fi
    fails=$((fails + 1))
    log "$name: trainer failed (rc $rc, failure $fails in a row) at update $(status_update); last lines of $SLOG:"
    tail -n 3 "$SLOG" 2>/dev/null | cut -c1-200 | while IFS= read -r l; do log "  | $l"; done
    if [ $fails -ge 3 ]; then log "$name: 3 failures in a row: leaving the training"; return 3; fi
    if [ "$PH_COMPILE_OFF" = 0 ] && compile_on; then
      PH_COMPILE_OFF=1; log "$name: retrying with --compile off for the rest of the phase"
    fi
    sleep "$RETRY_SLEEP"
  done
}

# ------------------------------------------------------------------------------------------------ smoke mode
if [ -n "$SMOKE" ]; then
  log "smoke: $RUN, compile $SMOKE, 12 updates (timeout $SMOKE_TIMEOUT_S s)"
  args=("${BASE[@]}" "${KICK_ON[@]}" --lr "$LR_MAIN" --max-updates 12 --max-hours 1 ${EXTRA_A[@]+"${EXTRA_A[@]}"}
        --compile "$SMOKE")
  TO=$(command -v timeout || true)
  echo "=== $(date -u '+%F %T') smoke: $TRAIN $RUN 12 2048 ${args[*]}" >> "$SLOG"
  # shellcheck disable=SC2086
  ${TO:+$TO -k 60 $SMOKE_TIMEOUT_S} $TRAIN "$RUN" 12 2048 "${args[@]}" >> "$SLOG" 2>&1 < /dev/null; rc=$?
  log "smoke: trainer exit rc $rc (log $SLOG)"
  python3 -I "$HERE/kick_smoke_summary.py" "$RUN" || log "smoke summary failed"
  finish "smoke finished (rc $rc)"; exit $rc
fi

# ------------------------------------------------------------------------------------------------ GCS mirror
start_sync() {
  [ "$SYNC" = 1 ] || return 0
  if [ -f "$SYNCPIDF" ] && kill -0 "$(cat "$SYNCPIDF")" 2>/dev/null; then return 0; fi
  setsid nohup python3 "$STS/gcs_sync.py" --key "$STS/gcs-sts2-ckpt.json" --bucket "$BUCKET" --prefix runs \
    --run "$RUN" --interval 60 --min-age 60 >> "$RUN.gcs_sync.log" 2>&1 < /dev/null &
  echo $! > "$SYNCPIDF"
  log "started gcs_sync for $RUN (pid $(cat "$SYNCPIDF"), log $RUN.gcs_sync.log)"
}
upload() { $UPLOAD --key "$STS/gcs-sts2-ckpt.json" --bucket "$BUCKET" --run "$RUN" "$@" >> "$FLOG" 2>&1; }
if [ "$SYNC" = 1 ]; then
  start_sync
  upload line.env || log "line.env upload failed (retried at the end)"
fi

DL=$DEADLINE_EPOCH
DLS=$(date -u -d "@$DL" '+%F %T' 2>/dev/null || date -u -r "$DL" '+%F %T')
log "start: run $RUN, bundle $BUNDLE, teacher $TEACHER, training deadline $DLS UTC" \
    "($(hours_until "$DL") h left after the start margin), update $(status_update)"

# ------------------------------------------------------------------------------------------------ training
TRAINING=1   # 0 once the chain must go to the final stage
i=0
for pair in $WARMUP; do
  [ $TRAINING = 1 ] || break
  i=$((i + 1)); U=${pair%%:*}; LR=${pair#*:}
  run_phase "W$i" "$U" "$DL" "${KICK_ON[@]}" --max-updates "$U" --lr "$LR"
  case $? in 0) ;; 2) log "deadline reached during the warm-up: final stage"; TRAINING=0 ;; *) TRAINING=0 ;; esac
done
if [ $TRAINING = 1 ]; then
  KT=$((KICK_HOLD + KICK_ANNEAL))
  run_phase K "$KT" "$DL" "${KICK_ON[@]}" --max-updates "$KT" --lr "$LR_MAIN"
  case $? in 0) ;; 2) log "deadline reached during the imitation phase: final stage"; TRAINING=0 ;; *) TRAINING=0 ;; esac
fi
TAIL_S=$(awk -v h="$TAIL_HOURS" 'BEGIN { printf "%d", h * 3600 }')
if [ $TRAINING = 1 ]; then
  run_phase M 0 $((DL - TAIL_S)) "${KICK_OFF[@]}" --max-updates 0 --lr "$LR_MAIN"
  [ $? -eq 3 ] && TRAINING=0
fi
if [ $TRAINING = 1 ]; then
  NT=$(echo $TAIL_LRS | wc -w | tr -d ' '); j=0
  PH_CAP_H=$(awk -v h="$TAIL_HOURS" -v n="$NT" 'BEGIN { printf "%.3f", h / n }')
  for LR in $TAIL_LRS; do
    j=$((j + 1)); END=$((DL - TAIL_S + j * TAIL_S / NT))
    run_phase "T$j" 0 "$END" "${KICK_OFF[@]}" --max-updates 0 --lr "$LR"
    [ $? -eq 3 ] && { TRAINING=0; break; }
  done
  PH_CAP_H=""
fi
log "training over at update $(status_update)"

# ------------------------------------------------------------------------------------------------ final stage
F=$RUN/evals/final
mkdir -p "$F"
newest_ckpt() {   # the checkpoint with the highest update number (ckpt-N.pt or pinned-N.pt)
  local best="" bn=-1 f b n
  for f in "$RUN"/checkpoints/ckpt-*.pt "$RUN"/checkpoints/pinned-*.pt; do
    [ -f "$f" ] || continue
    b=${f##*/}; n=${b//[!0-9]/}; n=$((10#$n))
    if [ $n -gt $bn ]; then bn=$n; best=$f; fi
  done
  echo "$best"
}
run_eval() {   # OUT CHECKPOINT SEEDSET: skip a finished eval, redo an interrupted one from scratch
  local out=$1 ck=$2 set=$3
  if [ -f "$out/report.json" ]; then log "eval $out: report exists"; return 0; fi
  rm -rf "$out"; log "eval $out ($set, ${ck##*/})"
  echo "=== $(date -u '+%F %T') eval: $EV eval --out $out --seedset $set --checkpoint $ck" >> "$FLOG"
  $EV eval --out "$out" --threads 12 --device cuda --seedset "$set" --checkpoint "$ck" --policy greedy \
    --breaker off --macros all >> "$FLOG" 2>&1 < /dev/null || { log "eval $out failed (see $FLOG)"; return 1; }
}
compare() {   # SET: teacher vs student (delta = student - teacher)
  if [ ! -f "$F/teacher-$1/report.json" ] || [ ! -f "$F/student-$1/report.json" ]; then
    log "compare $1: an arm is missing"; return 0
  fi
  $EV compare "$F/teacher-$1" "$F/student-$1" --labels teacher,student --json "$F/compare-$1.json" \
    > "$F/compare-$1.txt" 2>&1 || log "compare $1 failed (see $F/compare-$1.txt)"
}
CK=$(newest_ckpt)
if [ -n "$CK" ]; then
  if [ "$EV" = "$EV_DEFAULT" ] && ! python3 -c 'import sts2train, sts2vec' > /dev/null 2>&1; then
    log "installing the bundle wheels for the evaluator"
    { python3 -m pip install --quiet -r "$BUNDLE/requirements-colab.txt" && python3 -m pip install --quiet --no-deps \
        --force-reinstall "$BUNDLE"/wheels/sts2vec-*.whl "$BUNDLE"/wheels/sts2train_smoke-*.whl; } >> "$FLOG" 2>&1 \
      || log "wheel install failed (see $FLOG)"
  fi
  prev=$(cat "$F/student-checkpoint.txt" 2>/dev/null || true)
  if [ -n "$prev" ] && [ "$prev" != "$CK" ]; then
    log "newest checkpoint changed ($prev -> $CK): redoing the student evals"; rm -rf "$F"/student-*
  fi
  echo "$CK" > "$F/student-checkpoint.txt"; echo "$TEACHER" > "$F/teacher-checkpoint.txt"
  log "final evals: student ${CK##*/} (status update $(status_update)), teacher $TEACHER"
  run_eval "$F/student-ab512" "$CK" "$AB"
  run_eval "$F/student-dev128" "$CK" "$DEV"
  if [ -f "$TEACHER" ]; then
    run_eval "$F/teacher-ab512" "$TEACHER" "$AB"
    run_eval "$F/teacher-dev128" "$TEACHER" "$DEV"
  else
    log "teacher checkpoint $TEACHER missing: no teacher evals"
  fi
  compare ab512; compare dev128
else
  log "no checkpoint under $RUN/checkpoints: no final evals"
fi
if python3 -I "$REPORT" "$RUN" --out "$RUN/final" >> "$FLOG" 2>&1; then log "report -> $RUN/final/summary.md"
else log "kick_report.py failed (see $FLOG)"; fi

if [ "$SYNC" = 1 ]; then
  sp=$(cat "$SYNCPIDF" 2>/dev/null || true)
  if [ -n "$sp" ] && kill "$sp" 2>/dev/null; then sleep 2; fi
  rm -f "$SYNCPIDF"
  ok=0
  for t in 1 2 3; do
    if python3 "$STS/gcs_sync.py" --key "$STS/gcs-sts2-ckpt.json" --bucket "$BUCKET" --prefix runs --run "$RUN" \
         --min-age 0 --once >> "$RUN.gcs_sync.log" 2>&1 && upload final line.env; then ok=1; break; fi
    log "upload attempt $t failed (see $FLOG and $RUN.gcs_sync.log)"; sleep 20
  done
  if upload --done; then log "uploaded runs/${RUN##*/}/final/DONE (all uploads ok: $ok)"
  else log "DONE marker upload failed"; fi
else
  log "SYNC=0: no bucket upload"
fi
finish ""
exit 0

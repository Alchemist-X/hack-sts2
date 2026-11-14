#!/bin/bash
# fool_go.sh [--dry-run] — the launcher start_line.sh starts on the VM
#   (`bash /content/sts2/start_line.sh fool_go.sh /content/sts2/runs/<run>.chain.log`; fool_provision.sh stage copies
#   start_line.sh and this file to /content/sts2/).
# Runs fool_chain.sh on SPEC (default /content/sts2/line.env) as a child, plus a dead-man timer: should the chain still
# run DEADMAN_GRACE_S (300) after the budget's hard end (CREATED + BUDGET_UNITS / UNITS_PER_HOUR h - STOP_MARGIN_S),
# the timer kills the chain's process tree and prints the terminal ": done" line itself, so the Tokyo keepalive stops
# the runtime even when the chain hangs. If the chain dies without its last line (SIGKILL), this prints one too.
# The chain is FOOL_DIR/fool_chain.sh (line.env; default: next to this script).
# --dry-run: print the hard end and the dead-man time, run the chain with --dry-run, exit.
set -u
STS=${STS:-/content/sts2}; SPEC=${SPEC:-$STS/line.env}; HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TAG=$(. "$SPEC" 2>/dev/null; echo "${TAG:-fool}")
FD=$(. "$SPEC" 2>/dev/null; echo "${FOOL_DIR:-}"); FD=${FD:-$HERE}   # the bundle's fool/ (line.env FOOL_DIR)
HARD=$(python3 -I - "$SPEC" <<'PY'
import sys
env = {}
for line in open(sys.argv[1]):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
c = int(float(env.get("CREATED", 0) or 0))
me = c + int(float(env.get("BUDGET_UNITS", 60)) / float(env.get("UNITS_PER_HOUR", 6.7)) * 3600)
print(me - int(float(env.get("STOP_MARGIN_S", 900))) if c else 0)
PY
)
GRACE=${DEADMAN_GRACE_S:-300}
if [ "${1:-}" = --dry-run ]; then
  echo "dry-run: spec $SPEC, hard end epoch $HARD, dead-man at $((HARD + GRACE))"
  exec bash "$FD/fool_chain.sh" "$SPEC" --dry-run
fi
bash "$FD/fool_chain.sh" "$SPEC" &
CH=$!
deadman() {
  [ "$HARD" -gt 0 ] || return 0
  while kill -0 "$CH" 2>/dev/null; do
    if [ "$(date +%s)" -ge $((HARD + GRACE)) ]; then
      echo "$(date -u '+%F %T') fool-$TAG: dead-man: the chain still runs $GRACE s after the budget's hard end: killing it"
      pkill -TERM -P "$CH" 2>/dev/null; kill -TERM "$CH" 2>/dev/null; sleep 20
      pkill -KILL -P "$CH" 2>/dev/null; kill -KILL "$CH" 2>/dev/null
      pkill -KILL -f "[s]ts2train.cli" 2>/dev/null
      echo "$(date -u '+%F %T') fool-$TAG: dead-man stop at the budget's hard end: done"
      return 0
    fi
    sleep "${DEADMAN_POLL:-30}"
  done
}
deadman &
DM=$!
wait "$CH"; rc=$?
kill "$DM" 2>/dev/null; wait "$DM" 2>/dev/null
LOG=$(readlink "/proc/$$/fd/1" 2>/dev/null || true)
if [ -z "$LOG" ] || ! tail -n 1 "$LOG" 2>/dev/null | grep -q ": done$"; then
  echo "$(date -u '+%F %T') fool-$TAG: chain ended without its last line (rc $rc): done"
fi
exit $rc

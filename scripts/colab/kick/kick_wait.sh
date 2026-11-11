#!/bin/bash
# kick_wait.sh RUN_NAME LOCAL_DIR [TIMEOUT_HOURS=27]   (runs on the Mac; README.md in this directory)
#
# Waits for the chain's terminal markers under gs://BUCKET/runs/RUN_NAME/final/: DONE (kick_chain.sh uploads it last,
# after the final evals, the report and the result uploads) or ABORTED (the chain's abnormal-exit path, best effort).
# Every WAIT_INTERVAL s (300) one `gcloud storage ls -l` of final/ under a 120 s alarm, plus the run's status.json
# update count for the progress line (one line per check). A marker older than NOT_BEFORE (epoch seconds, e.g. the
# runtime's creation time; default 0 = accept any) is ignored as a leftover of an earlier attempt. On DONE it copies
# final/summary.json, final/summary.md and evals/final/compare-*.{txt,json} into LOCAL_DIR (tmp + mv) and exits 0
# (exit 4 when summary.md could not be copied); on ABORTED it copies final/ABORTED and whatever summary exists and
# exits 5; after TIMEOUT_HOURS without a marker it exits 3.
# Env: BUCKET, WAIT_INTERVAL (300), NOT_BEFORE (0). Read-only on the bucket.
set -u
RN=${1:?usage: kick_wait.sh RUN_NAME LOCAL_DIR [TIMEOUT_HOURS]}; OUT=${2:?local dir}; TH=${3:-27}
BUCKET=${BUCKET:-gomoku-zero-20260816-ai-sts2train}; I=${WAIT_INTERVAL:-300}
P=gs://$BUCKET/runs/$RN
A() { perl -e 'alarm shift; exec @ARGV' "$@"; }
say() { echo "$(date '+%F %T') kick-wait[$RN]: $*"; }
get() {   # OBJECT LOCAL: copy one object (tmp + mv)
  A 120 gcloud storage cp -q "$1" "$2.tmp" < /dev/null > /dev/null 2>&1 && mv -f "$2.tmp" "$2"
}
NB=${NOT_BEFORE:-0}
marker() {   # NAME: true when final/NAME exists and was created at or after NOT_BEFORE (from the `ls -l` listing)
  printf '%s\n' "$LS" | python3 -I -c '
import sys, datetime
name, nb = sys.argv[1], int(float(sys.argv[2]))
for line in sys.stdin:
    f = line.split()
    if len(f) >= 3 and f[-1].endswith("/final/" + name):
        try:
            t = datetime.datetime.strptime(f[-2], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
        except ValueError:
            t = float("inf")   # an unexpected date format: accept the marker rather than wait forever
        sys.exit(0 if t >= nb else 2)
sys.exit(1)' "$1" "$NB"
  local r=$?
  [ $r = 2 ] && say "final/$1 predates NOT_BEFORE $NB: ignored (an earlier attempt)"
  return $r
}
mkdir -p "$OUT"
t0=$(date +%s); lim=$(awk -v h="$TH" 'BEGIN { printf "%d", h * 3600 }'); n=0
while :; do
  n=$((n + 1))
  LS=$(A 120 gcloud storage ls -l "$P/final/" < /dev/null 2>/dev/null)
  if marker ABORTED && ! marker DONE; then
    say "ABORTED present (check $n): the chain exited abnormally; copying what exists to $OUT"
    get "$P/final/ABORTED" "$OUT/ABORTED" && sed 's/^/    /' "$OUT/ABORTED"
    get "$P/final/summary.json" "$OUT/summary.json" || true
    get "$P/final/summary.md" "$OUT/summary.md" || true
    ls -l "$OUT"
    exit 5
  fi
  if marker DONE; then
    say "DONE present (check $n): copying the results to $OUT"
    get "$P/final/summary.json" "$OUT/summary.json" || say "no final/summary.json"
    get "$P/final/summary.md" "$OUT/summary.md" || say "no final/summary.md"
    for f in $(A 120 gcloud storage ls "$P/evals/final/compare-*" < /dev/null 2>/dev/null); do
      get "$f" "$OUT/${f##*/}" || say "copy of $f failed"
    done
    ls -l "$OUT"
    [ -s "$OUT/summary.md" ] || { say "summary.md missing"; exit 4; }
    exit 0
  fi
  el=$(( $(date +%s) - t0 ))
  u=$(A 120 gcloud storage cat "$P/status.json" < /dev/null 2>/dev/null | python3 -I -c 'import json, sys
try:
    d = json.load(sys.stdin); print("trainer at update %s (%s, %s)" % (d.get("update"), d.get("state"), d.get("updated_at")))
except Exception:
    print("no status.json yet")')
  say "check $n, $(( el / 60 )) min: no DONE yet; $u"
  if [ "$el" -ge "$lim" ]; then say "no DONE after $TH h: giving up"; exit 3; fi
  sleep "$I"
done

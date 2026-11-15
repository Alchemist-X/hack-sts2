#!/bin/bash
# fool_fetch.sh [--dry-run] [status|alerts|results] [RUN_NAME] [DEST]   (Mac side, optional, read-only)
#
# Reads what the VM wrote to the bucket; the run never needs it (nothing on the Mac is part of the run).
#   status   print runs/<RUN>/fool-status.txt and the last guard / alert rows
#   alerts   list runs/<RUN>/alerts/ (one object per alert, uploaded by the trainer's --alert-cmd)
#   results  copy runs/<RUN>/final/ (summary.md, summary.json, DONE or ABORTED) to DEST (default tmp/<RUN>/final)
# Uses the Mac's gcloud / gsutil login (no key file). --dry-run prints the gsutil commands only.
set -u
DRY=0; [ "${1:-}" = --dry-run ] && { DRY=1; shift; }
WHAT=${1:-status}; RUN=${2:-${RUN_NAME:-fool-a0-01}}   # name the run (or source its .env): two runs can be live
BUCKET=${BUCKET:-gomoku-zero-20260816-ai-sts2train}
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
DEST=${3:-$REPO/tmp/$RUN/final}
P=gs://$BUCKET/runs/$RUN
G() { if [ $DRY = 1 ]; then printf 'would run:'; printf ' %q' "$@"; echo; else perl -e 'alarm 300; exec @ARGV' "$@"; fi; }
case "$WHAT" in
  status) G gsutil -q cat "$P/fool-status.txt"; G gsutil -q cat "$P/guard.jsonl" ;;
  alerts) G gsutil ls -l "$P/alerts/" ;;
  results) [ $DRY = 1 ] || mkdir -p "$DEST"; G gsutil -m cp -r "$P/final/*" "$DEST/"
           [ $DRY = 1 ] || { ls -la "$DEST"; [ -f "$DEST/DONE" ] && echo "DONE present" || echo "no DONE yet"; } ;;
  *) sed -n '2,9p' "$0"; exit 2 ;;
esac

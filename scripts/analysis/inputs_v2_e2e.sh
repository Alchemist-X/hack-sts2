#!/usr/bin/env bash
# Model inputs version 2, end to end on the student (docs/model-inputs-v2-2026-11-14.md), inside the test container
# (scratchpad diag_remote.sh / scripts/test_remote.sh: /work, the checkpoint at tmp/ckpt/): transplant, equality on
# real decisions of every type, greedy dev-128 (loop breaker off, the checkpoint's macros, cpu) of the original and
# of the transplant, per-seed comparison. Outputs under tmp/inputs-v2/.
set -uo pipefail
THREADS="${THREADS:-3}"
O=tmp/inputs-v2
ORIG="${ORIG:-tmp/ckpt/student-k20-u4440.pt}"
V2="$O/student-k20-u4440-v2.pt"
TR=(uv run --project sim/tools/train)
mkdir -p "$O"
say() { echo "== $(date -u +%FT%TZ) $*"; }
say transplant
"${TR[@]}" sts2train transplant-inputs "$ORIG" --out "$V2" || exit 11
say equality
"${TR[@]}" python scripts/analysis/inputs_v2_check.py equal "$ORIG" "$V2" --out "$O/equal.json" --threads "$THREADS"
eq=$?
for arm in orig v2; do
  ck="$ORIG"; [[ $arm == v2 ]] && ck="$V2"
  say "eval $arm"
  t0=$SECONDS
  "${TR[@]}" sts2train eval --seedset silent-a10-dev-v1 --checkpoint "$ck" --loop-breaker off --threads "$THREADS" \
    --device cpu --out "$O/eval-$arm" > "$O/eval-$arm.log" 2>&1 || { tail -20 "$O/eval-$arm.log"; exit 12; }
  tail -4 "$O/eval-$arm.log"; say "eval $arm took $((SECONDS - t0)) s"
done
say compare
"${TR[@]}" python scripts/analysis/inputs_v2_check.py compare "$O/eval-orig" "$O/eval-v2" --out "$O/compare.json"
cmp=$?
say "done: equality rc $eq, compare rc $cmp"
exit $(( eq != 0 || cmp != 0 ))

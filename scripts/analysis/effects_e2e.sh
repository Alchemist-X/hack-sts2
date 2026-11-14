#!/usr/bin/env bash
# Effect descriptors, end to end on the student (docs/model-effects-2026-11-14.md), inside the test container
# (scratchpad diag_remote.sh / scripts/test_remote.sh: /work, the checkpoint at tmp/ckpt/). Outputs under tmp/effects-e2e/.
#
#   STAGE=equal   transplants (inputs v2 -> V2, effects -> E, both -> V2E), then equality on real decisions of every
#                 decision type (effects_check.py equal: base vs v2 / e / v2e, and v2 vs v2e) with forward times
#   STAGE=eval    (transplants if missing) greedy dev-128 of V2E with the rules forced to v0.111.0
#                 (STS2SIM_GAME_VERSION=0.111.0), loop breaker off, cpu, the checkpoint's macros; compared per seed
#                 with BASELINE (the pre-migration eval of the original student, default tmp/baseline/eval-orig). If any
#                 seed differs, the untransplanted student is evaluated the same way and all three are compared.
#   STAGE=all     both
set -uo pipefail
THREADS="${THREADS:-3}"
STAGE="${STAGE:-all}"
O=tmp/effects-e2e
ORIG="${ORIG:-tmp/ckpt/student-k20-u4440.pt}"
BASELINE="${BASELINE:-tmp/baseline/eval-orig}"
RULES="${RULES:-0.111.0}"
V2="$O/student-v2.pt"; E="$O/student-eff.pt"; V2E="$O/student-v2-eff.pt"
TR=(uv run --project sim/tools/train)
mkdir -p "$O"
say() { echo "== $(date -u +%FT%TZ) $*"; }

transplants() {
  [[ -f "$V2" ]] || { say "transplant-inputs"; "${TR[@]}" sts2train transplant-inputs "$ORIG" --out "$V2" || exit 11; }
  [[ -f "$V2E" ]] || { say "transplant-effects (v2)"; "${TR[@]}" sts2train transplant-effects "$V2" --out "$V2E" || exit 11; }
  [[ -f "$E" ]] || { say "transplant-effects (v1)"; "${TR[@]}" sts2train transplant-effects "$ORIG" --out "$E" || exit 11; }
}

evaluate() {   # NAME CHECKPOINT
  say "eval $1 (rules $RULES)"
  local t0=$SECONDS
  STS2SIM_GAME_VERSION="$RULES" "${TR[@]}" sts2train eval --seedset silent-a10-dev-v1 --checkpoint "$2" \
    --loop-breaker off --threads "$THREADS" --device cpu --out "$O/eval-$1" > "$O/eval-$1.log" 2>&1 \
    || { tail -20 "$O/eval-$1.log"; exit 12; }
  grep -m1 "sts2sim: rules version" "$O/eval-$1.log" || { say "the rules switch did not report: refusing the result"; exit 13; }
  tail -4 "$O/eval-$1.log"; say "eval $1 took $((SECONDS - t0)) s"
}

rc=0
transplants
if [[ $STAGE == equal || $STAGE == all ]]; then
  say equality
  "${TR[@]}" python scripts/analysis/effects_check.py equal "$ORIG" v2="$V2" e="$E" v2e="$V2E" --pairs v2:v2e \
    --out "$O/equal.json" --threads "$THREADS" || rc=1
fi
if [[ $STAGE == eval || $STAGE == all ]]; then
  evaluate v2e-v111 "$V2E"
  say "compare with $BASELINE"
  if "${TR[@]}" python scripts/analysis/effects_check.py compare "$BASELINE" "$O/eval-v2e-v111" \
      --out "$O/compare-v2e.json"; then
    say "every seed identical"
  else
    rc=1
    evaluate orig-v111 "$ORIG"
    "${TR[@]}" python scripts/analysis/effects_check.py compare "$BASELINE" "$O/eval-orig-v111" "$O/eval-v2e-v111" \
      --out "$O/compare-all.json"
    "${TR[@]}" python scripts/analysis/effects_check.py compare "$O/eval-orig-v111" "$O/eval-v2e-v111" \
      --out "$O/compare-orig-v111-vs-v2e.json"
  fi
fi
say "done rc $rc"
exit $rc

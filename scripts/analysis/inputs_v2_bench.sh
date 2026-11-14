#!/usr/bin/env bash
# bench-update of the student architecture, version 1 and version 2, alternated twice (shared CPU box: noisy).
set -uo pipefail
T="${THREADS:-3}"; O=tmp/inputs-v2-bench; mkdir -p "$O"
for rep in 1 2; do for arm in v1 v2; do
  flag=(); [[ $arm == v2 ]] && flag=(--inputs-v2)
  echo "== rep $rep $arm"
  uv run --project sim/tools/train sts2train bench-update --device cpu --d-model 384 --state-dim 768 --depth 8 --heads 8 \
    --deck-counts --aux-heads "${flag[@]}" --minibatch 128 --steps 6 --warmup 2 --infer-steps 6 --torch-threads "$T" \
    --compile off --json "$O/bench-$arm-$rep.json" 2>&1 | grep -E "parameters|update:|rollout inference|Error"
done; done

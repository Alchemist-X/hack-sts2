#!/usr/bin/env bash
# Effect descriptors: CPU training smoke from the transplanted student + cost (docs/model-effects-2026-11-14.md), inside
# the test container (/work; the checkpoint at tmp/ckpt/). Two short resumed runs with the same small settings from the
# same update: the student with inputs v2 (arm v2) and the same checkpoint with the effect path added (arm v2e,
# transplant-effects of the v2 checkpoint); then a second session of the v2e run (resume), the gradient / movement of the
# new parameters (effects_grads.py), and bench-update of both architectures. Peak RSS of every step is printed
# ("max_rss_mb"). Outputs under tmp/effects-smoke/.
set -uo pipefail
THREADS="${THREADS:-3}"
O=tmp/effects-smoke
ORIG="${ORIG:-tmp/ckpt/student-k20-u4440.pt}"
TR=(uv run --project sim/tools/train)
say() { echo "== $(date -u +%FT%TZ) $*"; }
rss() {   # FILE CMD... : runs CMD, writes its peak RSS (largest waited descendant) to FILE
  "${TR[@]}" python -c 'import resource, subprocess, sys
r = subprocess.call(sys.argv[2:])
open(sys.argv[1], "w").write("max_rss_mb %.0f\n" % (resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024))
sys.exit(r)' "$@"
}
rm -rf "$O"; mkdir -p "$O/v2/checkpoints" "$O/v2e/checkpoints"
U=$("${TR[@]}" python -c "import torch,sys; print(int(torch.load(sys.argv[1], map_location='cpu', weights_only=False)['updates']))" "$ORIG")
N=$(printf '%07d' "$U")
say "transplants (update $U)"
"${TR[@]}" sts2train transplant-inputs "$ORIG" --out "$O/v2/checkpoints/ckpt-$N.pt" || exit 11
"${TR[@]}" sts2train transplant-effects "$O/v2/checkpoints/ckpt-$N.pt" --out "$O/v2e/checkpoints/ckpt-$N.pt" || exit 11
cp "$O/v2e/checkpoints/ckpt-$N.pt" "$O/transplant-start.pt"; cp "$O/v2/checkpoints/ckpt-$N.pt" "$O/v2-start.pt"
SMALL=(--device cpu --compile off --no-amp --allow-big-local --envs 32 --rollout 16 --minibatch 128 --threads "$THREADS"
       --torch-threads "$THREADS" --eval-every 0 --eval-at "" --ckpt-every 1 --ckpt-every-min 0 --keep-ckpts 4
       --log-every 1)
for arm in v2 v2e; do
  say "train $arm: 3 updates"
  rss "$O/rss-$arm.txt" "${TR[@]}" sts2train train --resume auto --out "$O/$arm" --max-updates $((U + 3)) "${SMALL[@]}" \
    > "$O/train-$arm.log" 2>&1 || { tail -30 "$O/train-$arm.log"; exit 12; }
  tail -3 "$O/train-$arm.log"; cat "$O/rss-$arm.txt"
done
say "train v2e: resume, 2 more updates"
"${TR[@]}" sts2train train --resume auto --out "$O/v2e" --max-updates $((U + 5)) "${SMALL[@]}" \
  > "$O/train-v2e-resume.log" 2>&1 || { tail -30 "$O/train-v2e-resume.log"; exit 13; }
tail -3 "$O/train-v2e-resume.log"
grep -i "effect" "$O/train-v2e-resume.log" | head -5
say "gradients and movement of the new parameters"
"${TR[@]}" python scripts/analysis/effects_grads.py "$O/transplant-start.pt" "$O/v2e" --out "$O/grads.json" \
  --threads "$THREADS" || exit 14
for arm in v2 v2e; do
  say "bench-update $arm"
  flag=(--inputs-v2); [[ $arm == v2e ]] && flag=(--inputs-v2 --inputs-effects)
  rss "$O/rss-bench-$arm.txt" "${TR[@]}" sts2train bench-update --device cpu --d-model 384 --state-dim 768 --depth 8 \
    --heads 8 --deck-counts --aux-heads "${flag[@]}" --minibatch 128 --steps 6 --warmup 2 --infer-steps 6 \
    --torch-threads "$THREADS" --compile off --json "$O/bench-$arm.json" > "$O/bench-$arm.log" 2>&1
  tail -6 "$O/bench-$arm.log"
  cat "$O/rss-bench-$arm.txt"
done
say "forward cost per decision type (v1 / v2 / v2e interleaved) and the table step alone"
"${TR[@]}" sts2train transplant-effects "$ORIG" --out "$O/student-eff.pt" > /dev/null || exit 15
"${TR[@]}" python scripts/analysis/effects_check.py cost v1="$ORIG" e="$O/student-eff.pt" \
  v2="$O/v2-start.pt" v2e="$O/transplant-start.pt" --out "$O/cost.json" --threads "$THREADS" || exit 16
say done

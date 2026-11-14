#!/usr/bin/env bash
# Model inputs version 2: CPU training smoke from the transplanted student + cost (docs/model-inputs-v2-2026-11-14.md),
# inside the test container (/work; the checkpoint at tmp/ckpt/). Two short resumed runs with the same small settings
# from the same update: the original student (version 1) and its transplant (version 2); then a second session of the
# v2 run (resume), the gradient / movement of the new parameters (inputs_v2_grads.py), and bench-update of both
# architectures. Outputs under tmp/inputs-v2-smoke/.
set -uo pipefail
THREADS="${THREADS:-3}"
O=tmp/inputs-v2-smoke
ORIG="${ORIG:-tmp/ckpt/student-k20-u4440.pt}"
TR=(uv run --project sim/tools/train)
say() { echo "== $(date -u +%FT%TZ) $*"; }
rm -rf "$O"; mkdir -p "$O/v1/checkpoints" "$O/v2/checkpoints"
U=$("${TR[@]}" python -c "import torch,sys; print(int(torch.load(sys.argv[1], map_location='cpu', weights_only=False)['updates']))" "$ORIG")
N=$(printf '%07d' "$U")
cp "$ORIG" "$O/v1/checkpoints/ckpt-$N.pt"
say "transplant (update $U)"
"${TR[@]}" sts2train transplant-inputs "$ORIG" --out "$O/v2/checkpoints/ckpt-$N.pt" || exit 11
cp "$O/v2/checkpoints/ckpt-$N.pt" "$O/transplant-start.pt"
SMALL=(--device cpu --compile off --no-amp --allow-big-local --envs 32 --rollout 16 --minibatch 128 --threads "$THREADS"
       --torch-threads "$THREADS" --eval-every 0 --eval-at "" --ckpt-every 1 --ckpt-every-min 0 --keep-ckpts 4
       --log-every 1)
for arm in v1 v2; do
  say "train $arm: 3 updates"
  "${TR[@]}" sts2train train --resume auto --out "$O/$arm" --max-updates $((U + 3)) "${SMALL[@]}" \
    > "$O/train-$arm.log" 2>&1 || { tail -30 "$O/train-$arm.log"; exit 12; }
  tail -3 "$O/train-$arm.log"
done
say "train v2: resume, 2 more updates"
"${TR[@]}" sts2train train --resume auto --out "$O/v2" --max-updates $((U + 5)) "${SMALL[@]}" \
  > "$O/train-v2-resume.log" 2>&1 || { tail -30 "$O/train-v2-resume.log"; exit 13; }
tail -3 "$O/train-v2-resume.log"
say "gradients and movement of the new parameters"
"${TR[@]}" python scripts/analysis/inputs_v2_grads.py "$O/transplant-start.pt" "$O/v2" --out "$O/grads.json" \
  --threads "$THREADS" || exit 14
for arm in v1 v2; do
  say "bench-update $arm"
  flag=(); [[ $arm == v2 ]] && flag=(--inputs-v2)
  "${TR[@]}" sts2train bench-update --device cpu --d-model 384 --state-dim 768 --depth 8 --heads 8 --deck-counts \
    --aux-heads "${flag[@]}" --minibatch 128 --steps 6 --warmup 2 --infer-steps 6 --torch-threads "$THREADS" \
    --compile off --json "$O/bench-$arm.json" 2>&1 | tail -6
done
say done

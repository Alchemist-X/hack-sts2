#!/usr/bin/env bash
# refresh-effects --extend on the real Fool run-1 checkpoint (docs/model-effects-refresh-2026-11-15.md), inside the test
# container (/work; the checkpoint at $CK, default tmp/ck/pinned-0005700.pt). Outputs under tmp/effects-extend/.
#   1. effects_extend_check.py: synthetic next descriptor version (tmp/effects-extend/plus), the upgrade, encoder rows
#      and real Fool A10 decisions old vs upgraded (exit 1 when an unchanged item / clean decision differs);
#   2. CPU training from the upgraded checkpoint (arm up, the plus tables) and from the original (arm base, the
#      library's tables), 3 updates each with the same small settings at Ascension 10; then a second session of arm up
#      (resume of a checkpoint the trainer itself wrote after the upgrade), 2 more updates.
set -uo pipefail
THREADS="${THREADS:-4}"
CK="${CK:-tmp/ck/pinned-0005700.pt}"
O="${O:-tmp/effects-extend}"     # a fresh directory per run (the arms resume from their own checkpoints)
TR=(uv run --project sim/tools/train)
say() { echo "== $(date -u +%FT%TZ) $*"; }
test -s "$CK" || { echo "no checkpoint at $CK"; exit 10; }
mkdir -p "$O"
say "check (upgrade, encoder rows, real decisions)"
"${TR[@]}" python scripts/analysis/effects_extend_check.py "$CK" --work "$O" --out "$O/check.json" \
  --threads "$THREADS" --per-cat "${PER_CAT:-64}" > "$O/check.log" 2>&1
rc=$?
tail -40 "$O/check.log"
(( rc == 0 )) || { echo "check failed ($rc)"; exit 11; }
say "check with rare touched items (most Fool decisions free of them)"
"${TR[@]}" python scripts/analysis/effects_extend_check.py "$CK" --work "$O/rare" --out "$O/rare/check.json" \
  --threads "$THREADS" --per-cat "${PER_CAT:-64}" --picks rare > "$O/check-rare.log" 2>&1
rc=$?
tail -25 "$O/check-rare.log"
(( rc == 0 )) || { echo "rare check failed ($rc)"; exit 11; }
if [[ -n "${V7_TABLES:-}" ]]; then
  say "check with the real next-version tables $V7_TABLES"
  "${TR[@]}" python scripts/analysis/effects_extend_check.py "$CK" --work "$O/real" --out "$O/real/check.json" \
    --threads "$THREADS" --per-cat "${PER_CAT:-64}" --tables "$V7_TABLES" > "$O/check-real.log" 2>&1
  rc=$?
  tail -25 "$O/check-real.log"
  (( rc == 0 )) || { echo "real-tables check failed ($rc)"; exit 11; }
fi
U=$("${TR[@]}" python -c "import torch,sys; print(int(torch.load(sys.argv[1], map_location='cpu', weights_only=False)['updates']))" "$CK")
N=$(printf '%07d' "$U")
for arm in up base; do mkdir -p "$O/$arm/checkpoints"; done
cp "$O/upgraded.pt" "$O/up/checkpoints/ckpt-$N.pt"
cp "$CK" "$O/base/checkpoints/ckpt-$N.pt"
SMALL=(--device cpu --compile off --no-amp --allow-big-local --ascension 10 --envs 32 --rollout 16 --minibatch 128
       --threads "$THREADS" --torch-threads "$THREADS" --eval-every 0 --eval-at "" --ckpt-every 1 --ckpt-every-min 0
       --keep-ckpts 4 --log-every 1 --max-hours 1)
for arm in up base; do
  say "train $arm: 3 updates from $U"
  if [[ $arm == up ]]; then export STS2_EFFECTS_DIR="$PWD/$O/plus"; else unset STS2_EFFECTS_DIR; fi
  "${TR[@]}" sts2train train --resume auto --out "$O/$arm" --max-updates $((U + 3)) "${SMALL[@]}" \
    > "$O/train-$arm.log" 2>&1 || { tail -40 "$O/train-$arm.log"; exit 12; }
  grep -iE "effect descriptors|resumed from" "$O/train-$arm.log" | head -4
  tail -4 "$O/train-$arm.log"
done
say "train up: second session, 2 more updates"
export STS2_EFFECTS_DIR="$PWD/$O/plus"
"${TR[@]}" sts2train train --resume auto --out "$O/up" --max-updates $((U + 5)) "${SMALL[@]}" \
  > "$O/train-up-resume.log" 2>&1 || { tail -40 "$O/train-up-resume.log"; exit 13; }
grep -iE "effect descriptors|resumed from" "$O/train-up-resume.log" | head -4
tail -4 "$O/train-up-resume.log"
say "metrics"
sim/tools/train/.venv/bin/python - "$O" <<'PY'
import json, sys
import torch
o = sys.argv[1]
for arm in ("base", "up"):
    for l in open(f"{o}/{arm}/metrics.jsonl"):
        r = json.loads(l)
        print(arm, {k: r.get(k) for k in ("update", "session", "loss", "pg_loss", "v_loss", "approx_kl", "entropy",
                                           "grad_norm", "clip_frac")})
ck = torch.load(sorted(__import__("glob").glob(f"{o}/up/checkpoints/ckpt-*.pt"))[-1], map_location="cpu",
                weights_only=False)
m0 = torch.load(f"{o}/upgraded.pt", map_location="cpu", weights_only=False)["model"]
for k in sorted(m0):
    if k.startswith("eff_enc.clause_ext") or k.startswith("eff_enc.item_ext") or k.startswith("eff_enc.item_cat_emb.syn") \
            or k in ("eff_enc.cat_emb.effect.weight", "eff_enc.cat_emb.trig_filter.weight", "eff_out_cards.weight"):
        a, b = m0[k], ck["model"][k]
        print("moved", k, tuple(a.shape), "max abs change %.3g" % float((a - b).abs().max()),
              "norm after %.3g" % float(b.norm()))
print("parts in the trainer's own checkpoint:", len(ck["spec"]["effects"].get("encoder_parts", [])),
      "descriptor version", ck["spec"]["effects"]["descriptor_version"], "updates", ck["updates"])
PY
say done

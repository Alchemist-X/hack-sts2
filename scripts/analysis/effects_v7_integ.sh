#!/usr/bin/env bash
# Descriptor v6 -> v7 on a trained checkpoint, end to end (inside the test container, /work; docs/model-effects-refresh-
# 2026-11-15.md "v7 integration"). Inputs under tmp/ (never committed):
#   $CK      the trained v6 checkpoint (default tmp/ck/pinned-0005700.pt)
#   $V6      the v6 descriptor tables it was trained with (default tmp/v6tables: sim/tools/effects/out/v0.113.0 of
#            train/fool-arms 509d552); the library default (sim/tools/effects/out/v0.113.0 of this tree) is v7
#   $O       a fresh output directory (default tmp/integ)
# Steps:
#   1. the upgrade with the CLI (sts2train refresh-effects --extend) -> $O/upgraded.pt
#   2. scripts/analysis/effects_extend_check.py --tables <v7>: the same upgrade again (weights hash must equal 1.),
#      encoder rows and residual tables per item, real Fool A10 decisions from random play, old vs upgraded
#   3. sanity eval, greedy, CPU: the first 32 games of fool-a10-dev-s128 (a path copy), the original checkpoint (its
#      own v6 tables) and the upgraded one (v7 tables); mean progress, games identical
#   4. CPU training from the upgraded checkpoint with the stage-1 flag list of run 2 at tiny CPU sizes, 3 updates,
#      periodic evaluations off: loss finite, monitor fields present, descriptor version 7 kept in the trainer's own
#      checkpoint
set -uo pipefail
THREADS="${THREADS:-4}"
CK="${CK:-tmp/ck/pinned-0005700.pt}"
V6="${V6:-tmp/v6tables}"
O="${O:-tmp/integ}"
V7="$PWD/sim/tools/effects/out/v0.113.0"
TR=(uv run --project sim/tools/train)
PY=sim/tools/train/.venv/bin/python
say() { echo "== $(date -u +%FT%TZ) $*"; }
test -s "$CK" || { echo "no checkpoint at $CK"; exit 10; }
test -s "$V6/manifest.json" || { echo "no v6 tables at $V6"; exit 10; }
test ! -e "$O" || { echo "$O exists: use a fresh O"; exit 10; }
mkdir -p "$O"
sha256sum "$CK"

say "1. upgrade (CLI)"
"${TR[@]}" sts2train refresh-effects "$CK" --extend --tables "$V7" --old-tables "$V6" --out "$O/upgraded.pt" \
  2>&1 | tee "$O/upgrade.log"
test -s "$O/upgraded.pt" || { echo "upgrade failed"; exit 11; }

say "2. encoder rows and real decisions (effects_extend_check.py, real v7 tables)"
STS2_EFFECTS_DIR="$PWD/$V6" "${TR[@]}" python scripts/analysis/effects_extend_check.py "$CK" --work "$O/check" \
  --out "$O/check/check.json" --threads "$THREADS" --per-cat "${PER_CAT:-64}" --tables "$V7" > "$O/check.log" 2>&1
rc=$?
tail -30 "$O/check.log"
$PY - "$O" <<'PY'
import json, sys
import torch
o = sys.argv[1]
a = torch.load(f"{o}/upgraded.pt", map_location="cpu", weights_only=False)
b = torch.load(f"{o}/check/upgraded.pt", map_location="cpu", weights_only=False)
same = sorted(a["model"]) == sorted(b["model"]) and all(torch.equal(a["model"][k], b["model"][k]) for k in a["model"])
print("CLI upgrade == check upgrade (every tensor):", same, "| weights_hash", a.get("weights_hash"), b.get("weights_hash"))
e = a["spec"]["effects"]
print("upgraded record: descriptor version", e.get("descriptor_version"), "columns", len(e.get("fields", [])),
      "parts", len(e.get("encoder_parts", [])))
r = json.load(open(f"{o}/check/check.json"))
print("touched items per kind:", r["plus"]["touched_counts"])
for k, v in r["encoder"].items():
    print("encoder", k, "rows", v["rows"], "rows differing", len(v["encoder_rows_differing"]),
          "untouched differing", len(v["untouched_rows_differing"]), "max abs diff (touched) %.4g" % v["max_abs_diff_touched"])
print("decisions", json.dumps(r["decisions"]["total"]))
for t, row in sorted(r["decisions"]["per_type"].items()):
    print("  ", t, json.dumps(row))
print("checks", json.dumps(r["checks"]))
json.dump({"cli_equals_check": same}, open(f"{o}/cli_vs_check.json", "w"))
PY
(( rc == 0 )) || { echo "check failed ($rc)"; exit 12; }

say "3. sanity eval: first 32 games of fool-a10-dev-s128, greedy, CPU"
$PY - "$O" <<'PY'
import json, sys
d = json.load(open("sim/tools/eval/seedsets/fool-a10-dev-s128.json"))
d = {**{k: v for k, v in d.items() if k not in ("games", "name", "id", "sha256", "frozen")}, "name": "fool-a10-dev-first32", "games": d["games"][:32]}
json.dump(d, open(sys.argv[1] + "/a10dev32.json", "w"))
print("games", len(d["games"]), "ascension", d.get("ascension"))
PY
STS2_EFFECTS_DIR="$PWD/$V6" "${TR[@]}" sts2train eval --out "$O/eval-before" --threads "$THREADS" --device cpu \
  --seedset "$O/a10dev32.json" --checkpoint "$CK" --policy greedy --loop-breaker off > "$O/eval-before.log" 2>&1 \
  || { tail -30 "$O/eval-before.log"; exit 13; }
tail -1 "$O/eval-before.log" | cut -c1-400
"${TR[@]}" sts2train eval --out "$O/eval-after" --threads "$THREADS" --device cpu \
  --seedset "$O/a10dev32.json" --checkpoint "$O/upgraded.pt" --policy greedy --loop-breaker off > "$O/eval-after.log" 2>&1 \
  || { tail -30 "$O/eval-after.log"; exit 13; }
tail -1 "$O/eval-after.log" | cut -c1-400
grep -iE "effect descriptor|tables" "$O/eval-before.log" "$O/eval-after.log" | head -6
$PY - "$O" <<'PY'
import json, sys
o = sys.argv[1]
r0, r1 = (json.load(open(f"{o}/eval-{s}/report.json")) for s in ("before", "after"))
g0 = {g["seed"]: g for g in r0["games"]}
g1 = {g["seed"]: g for g in r1["games"]}
keys = ("result", "floor", "act", "progress", "rooms_cleared", "steps", "turns", "illegal")
same = [s for s in g0 if s in g1 and all(g0[s].get(k) == g1[s].get(k) for k in keys)]
out = {"games": len(g0), "identical_games": len(same),
       "before": {k: r0["headline"].get(k) for k in ("progress_mean", "progress_ci95", "wins", "games", "floor_mean")},
       "after": {k: r1["headline"].get(k) for k in ("progress_mean", "progress_ci95", "wins", "games", "floor_mean")},
       "results_before": r0["headline"].get("results"), "results_after": r1["headline"].get("results"),
       "paired_diff_mean": sum(g1[s]["progress"] - g0[s]["progress"] for s in g0) / len(g0)}
print(json.dumps(out, indent=1))
json.dump(out, open(f"{o}/eval-compare.json", "w"), indent=1)
PY

say "4. CPU training from the upgraded checkpoint, stage-1 flags, 3 updates"
U=$($PY -c "import torch,sys; print(int(torch.load(sys.argv[1], map_location='cpu', weights_only=False)['updates']))" "$CK")
N=$(printf '%07d' "$U")
R="$O/train"
mkdir -p "$R/checkpoints"
cp "$O/upgraded.pt" "$R/checkpoints/ckpt-$N.pt"
"${TR[@]}" python -m sts2train.cli train --out "$R" --resume auto --threads "$THREADS" --envs 2048 \
  --characters FOOL --ascension 10 --inputs-v2 --inputs-effects --inputs-fool \
  --rollout 64 --minibatch 4096 --epochs 1 --device cpu --amp --compile default \
  --kick-coef 0 --kick-value-coef 0 --teacher none \
  --start-mode stream --start-saves none --harvest off --macros all --overlap off \
  --objective protocol --win-bonus 1.0 --acq-shaping --acq-deck-coef 0.003 --acq-relic-coef 0.01 \
  --acq-upgrade-coef 0.012 --boss-hp-bonus 0.1 --boss-hp-min-act 2 --cycle-cost 0.01 \
  --gamma 1.0 --lam 0.99 --clip 0.2 --vf-coef 0.5 --ent-coef 0.005 --max-grad-norm 0.5 \
  --step-cap 3000 --floor-step-cap 80 --loop-breaker off --eval-threads "$THREADS" \
  --best --ckpt-every 50 --ckpt-every-min 20 --keep-ckpts 6 --log-every 1 \
  --diag-all --ref-checkpoint "$O/upgraded.pt" --alert-stop-on-nan \
  --pin-every 1 --diag-every 1 --diag-probe-every 1 --ref-every 1 \
  --lr 1.25e-5 --max-updates $((U + 3)) --max-hours 1 \
  --envs 32 --rollout 16 --minibatch 128 --compile off --allow-big-local \
  --eval-every 0 --eval-at '' --eval-at-every 0 > "$O/train.log" 2>&1 || { tail -40 "$O/train.log"; exit 14; }
grep -iE "effect descriptor|resumed from|refus|error" "$O/train.log" | head -8
tail -3 "$O/train.log" | cut -c1-300
$PY - "$R" <<'PY'
import glob, json, math, sys
import torch
r = sys.argv[1]
m = [json.loads(l) for l in open(r + "/metrics.jsonl")]
for row in m:
    print("row", {k: row.get(k) for k in ("update", "session", "lr", "loss", "pg_loss", "v_loss", "approx_kl", "entropy",
                                          "grad_norm")})
fin = all(isinstance(x.get("loss"), (int, float)) and math.isfinite(x["loss"]) for x in m)
last = m[-1]
mon = {"inputs.fool_": sum(k.startswith("inputs.fool_") for k in last), "by_type.": sum(k.startswith("by_type.") for k in last),
       "diag": sum(k.startswith("diag") for k in last), "keys": len(last)}
evals = sum(1 for _ in open(r + "/evals.jsonl")) if glob.glob(r + "/evals.jsonl") else 0
cks = sorted(glob.glob(r + "/checkpoints/ckpt-*.pt"))
ck = torch.load(cks[-1], map_location="cpu", weights_only=False)
e = ck["spec"]["effects"]
out = {"updates": [x.get("update") for x in m], "loss_finite": fin, "monitor_fields": mon, "eval_rows": evals,
       "last_checkpoint": cks[-1], "ck_updates": ck["updates"], "descriptor_version": e.get("descriptor_version"),
       "columns": len(e.get("fields", [])), "parts": len(e.get("encoder_parts", []))}
print(json.dumps(out, indent=1))
json.dump(out, open(r + "/../train-summary.json", "w"), indent=1)
PY
say "INTEG-OK"

#!/usr/bin/env bash
# Stage-0 references for a Colab run that starts from a v7-upgraded checkpoint (inside the test container, /work).
# fool_smoke_check.py requires the start's 128-game baselines on fool-a10-dev-s128 / fool-a0-dev-s128 within BASE_TOL
# (0.03) of REF_A10 / REF_A0; run 1's GPU values (0.4586 / 0.7549) belong to the v6 checkpoint, not to the upgraded one.
# This plays, with the chain's own evaluation settings (greedy, loop breaker off, macros all), on CPU:
#   up-a10, up-a0   the upgraded checkpoint ($UP, library tables = v7) on the full sets -> REF_A10 / REF_A0
#   v6-a10          the original checkpoint ($CK, its own v6 tables) on fool-a10-dev-s128: CPU vs run 1's GPU 0.4586
# Outputs: $O/<name>/report.json and $O/refs.json.
set -uo pipefail
THREADS="${THREADS:-4}"
CK="${CK:-tmp/ck/pinned-0005700.pt}"
UP="${UP:-tmp/integ/upgraded.pt}"
V6="${V6:-tmp/v6tables}"
O="${O:-tmp/refs}"
TR=(uv run --project sim/tools/train)
say() { echo "== $(date -u +%FT%TZ) $*"; }
test -s "$UP" && test -s "$CK" || { echo "missing $UP or $CK"; exit 10; }
mkdir -p "$O"
ev() {  # NAME CHECKPOINT SEEDSET [env...]
  local n=$1 ck=$2 set=$3; shift 3
  say "eval $n ($set, $ck)"
  env "$@" "${TR[@]}" sts2train eval --out "$O/$n" --threads "$THREADS" --device cpu --seedset "$set" \
    --checkpoint "$ck" --policy greedy --loop-breaker off --macros all > "$O/$n.log" 2>&1 || { tail -20 "$O/$n.log"; return 1; }
  tail -1 "$O/$n.log" | cut -c1-300
}
ev up-a10 "$UP" fool-a10-dev-s128 || exit 11
ev up-a0 "$UP" fool-a0-dev-s128 || exit 11
ev v6-a10 "$CK" fool-a10-dev-s128 STS2_EFFECTS_DIR="$PWD/$V6" || exit 11
sim/tools/train/.venv/bin/python - "$O" <<'PY'
import json, sys
o = sys.argv[1]
r = {n: json.load(open(f"{o}/{n}/report.json"))["headline"] for n in ("up-a10", "up-a0", "v6-a10")}
out = {n: {k: h.get(k) for k in ("progress_mean", "progress_ci95", "wins", "games", "results")} for n, h in r.items()}
g = {n: {x["seed"]: x["progress"] for x in json.load(open(f"{o}/{n}/report.json"))["games"]} for n in ("up-a10", "v6-a10")}
out["paired_up_minus_v6_a10"] = sum(g["up-a10"][s] - g["v6-a10"][s] for s in g["v6-a10"]) / len(g["v6-a10"])
out["v6_cpu_minus_gpu_ref_a10"] = r["v6-a10"]["progress_mean"] - 0.458582015625
out["REF_A10"] = r["up-a10"]["progress_mean"]
out["REF_A0"] = r["up-a0"]["progress_mean"]
print(json.dumps(out, indent=1))
json.dump(out, open(f"{o}/refs.json", "w"), indent=1)
PY
say "REFS-OK"

#!/bin/bash
# g3_at_commit.sh COMMIT BUNDLES_V2_DIR [OUT_ROOT=tmp/g3-bisect]
# Builds Sts2Sim.Diff of COMMIT in a scratch export (git archive of sim/Sts2Sim.Core, sim/Sts2Sim.Diff, knowledge; nice 19,
# -m:2) and runs the G3 seed replay on BUNDLES_V2_DIR (sts2rec export-bundles-v2 output). Prints "<lineage> <floors agreed>"
# per run and the summary line. Built for bisecting which commit makes old recordings diverge earlier (v0.113.0 migration).
set -euo pipefail
C="$1"; V2="$2"; OUT="${3:-tmp/g3-bisect}"
TOP="$(git rev-parse --show-toplevel)"; B="$OUT/$C"; mkdir -p "$B"
git -C "$TOP" archive "$C" sim/Sts2Sim.Core sim/Sts2Sim.Diff knowledge | tar -x -C "$B"
( cd "$B" && nice -n 19 dotnet build sim/Sts2Sim.Diff/Sts2Sim.Diff.csproj -c Release -m:2 -nologo -v q > build.log 2>&1 ) || { tail -5 "$B/build.log"; exit 1; }
nice -n 19 dotnet "$B/sim/Sts2Sim.Diff/bin/Release/net9.0/Sts2Sim.Diff.dll" g3 "$V2" --report "$B/g3.json" > "$B/g3.log" 2>&1 || true
grep -oE '[0-9A-Z]{12}-[A-Z]+ \[[^]]*\]: [0-9]+/[0-9]+ segments agree, floors agreed [0-9]+' "$B/g3.log" | awk '{print $1, $NF}' | tr '\n' ' '; echo
tail -2 "$B/g3.log" | head -1 | cut -c1-200

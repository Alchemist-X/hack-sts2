#!/usr/bin/env bash
# fool_bundle.sh [--dry-run] [--no-aot] [--rev REV]   (Mac side; never uploads anything)
#
# Builds the self-contained Colab bundle of the Fool run from ONE commit (default HEAD; git archive, never the working
# tree): tmp/colab/sts2fool-<sha>.tar.gz. Contents (sts2fool-<sha>/...):
#   lib/Sts2Sim.Vec.so      linux-x64 NativeAOT build of sim/Sts2Sim.Vec at that commit (no .NET on the runtime)
#   wheels/*.whl            sts2vec and sts2train (pure python; run_train.sh installs them with --no-deps)
#   seedsets/*.json         every protocol seed set (the trainer's isolation guard reads all of them; the Fool sets
#                           fool-a0-dev-s128 / fool-a10-dev-s128 are the run's evaluation sets)
#   effects/v0.113.0/       the effect-descriptor tables (version 5); run_train.sh / fool_chain.sh export
#                           STS2_EFFECTS_DIR to it (an installed wheel cannot find sim/tools/effects/out by itself)
#   run_train.sh smoke_bundle.sh requirements-colab.txt   (scripts/train)
#   fool/                   scripts/colab/fool/* + kick_upload.py, start_line.sh (scripts/colab/kick), gcs_sync.py
#                           (scripts/colab/ops), w3m_fetch.py (scripts/colab): everything the VM side runs
#   manifest.json           commit, AOT key, whether the .so is present, size + sha256 of every file
# The converted start checkpoint is NOT in the bundle: the chain produces it on the runtime from the k20 student
# (fetched from the bucket by fool_provision.sh stage, sha256 checked) with transplant-inputs, -effects, -fool.
#
# The .so: AOT_SO=/path/Sts2Sim.Vec.so, else the cache tmp/colab/aot/<key>/Sts2Sim.Vec.so of scripts/train/
# make_colab_bundle.sh (key = git hashes of sim/Sts2Sim.Core, sim/Sts2Sim.Vec, Dockerfile, scripts/vec_publish_aot.sh).
# This script never builds it (that needs an amd64 Docker host over ssh: `scripts/train/make_colab_bundle.sh --aot-only`,
# an explicit operator step). Without it the build stops, unless --no-aot: then the bundle is built for inspection only,
# named sts2fool-<sha>-noaot.tar.gz, with "aot_present": false in its manifest (fool_provision.sh stage refuses it).
# --dry-run: print the commit, the AOT key and state, what would go in, and the output path; build nothing.
# uv builds the wheels offline (--offline): no network call.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$REPO"
DRY=0; NOAOT=0; REVARG=HEAD
while [ $# -gt 0 ]; do
  case "$1" in --dry-run) DRY=1 ;; --no-aot) NOAOT=1 ;; --rev) REVARG=$2; shift ;; *) sed -n '2,28p' "$0"; exit 2 ;; esac
  shift
done
REV="$(git rev-parse --verify "${REVARG}^{commit}")"
SHA="$(git rev-parse --short=10 "$REV")"
KEY="$(git rev-parse "${REV}:sim/Sts2Sim.Core" "${REV}:sim/Sts2Sim.Vec" "${REV}:Dockerfile" \
       "${REV}:scripts/vec_publish_aot.sh" | git hash-object --stdin | cut -c1-12)"
SO="${AOT_SO:-$REPO/tmp/colab/aot/$KEY/Sts2Sim.Vec.so}"
HAVE_SO=0; [ -f "$SO" ] && HAVE_SO=1
NAME="sts2fool-$SHA"; [ $HAVE_SO = 0 ] && NAME="$NAME-noaot"
OUT="$REPO/tmp/colab/$NAME.tar.gz"
PATHS=(sim/tools/vec sim/tools/train sim/tools/eval/seedsets sim/tools/effects/out/v0.113.0 scripts/train
       scripts/colab/fool scripts/colab/kick/kick_upload.py scripts/colab/kick/start_line.sh scripts/colab/ops/gcs_sync.py
       scripts/colab/w3m_fetch.py)
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "note: uncommitted changes in the working tree; the bundle is built from $SHA only" >&2
fi
echo "== commit $SHA ($REV), AOT key $KEY, library: $([ $HAVE_SO = 1 ] && echo "$SO" || echo "MISSING ($SO)")"
if [ $DRY = 1 ]; then
  echo "dry-run: would git-archive ${PATHS[*]} at $SHA, build the sts2vec / sts2train wheels offline, and write $OUT"
  for p in "${PATHS[@]}"; do
    n=$(git ls-tree -r --name-only "$REV" -- "$p" | wc -l | tr -d ' '); echo "   $n files  $p"
  done
  [ $HAVE_SO = 1 ] || echo "dry-run: the linux-x64 .so is missing: a real build needs AOT_SO=... or --no-aot (inspection only)"
  exit 0
fi
if [ $HAVE_SO = 0 ] && [ $NOAOT = 0 ]; then
  echo "the linux-x64 NativeAOT library for key $KEY is missing ($SO)." >&2
  echo "build it first (operator step, ssh to an amd64 Docker host): scripts/train/make_colab_bundle.sh --aot-only" >&2
  echo "or pass --no-aot for an inspection-only bundle" >&2
  exit 1
fi
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/sts2fool-stage.XXXXXX")"; trap 'rm -rf "$STAGE"' EXIT
B="$STAGE/$NAME"; mkdir -p "$B/lib" "$B/seedsets" "$B/wheels" "$B/effects" "$B/fool" "$STAGE/src"
git archive "$REV" "${PATHS[@]}" | tar xf - -C "$STAGE/src"
[ $HAVE_SO = 1 ] && cp "$SO" "$B/lib/Sts2Sim.Vec.so"
cp "$STAGE/src/sim/tools/eval/seedsets/"*.json "$B/seedsets/"
cp -R "$STAGE/src/sim/tools/effects/out/v0.113.0" "$B/effects/v0.113.0"
for p in vec train; do uv build --offline --quiet --wheel --out-dir "$B/wheels" "$STAGE/src/sim/tools/$p"; done
rm -f "$B/wheels/.gitignore"
for f in run_train.sh smoke_bundle.sh requirements-colab.txt; do cp "$STAGE/src/scripts/train/$f" "$B/$f"; done
cp "$STAGE/src/scripts/colab/fool/"* "$B/fool/" 2>/dev/null || true
rm -rf "$B/fool/tests"
cp "$STAGE/src/scripts/colab/kick/kick_upload.py" "$STAGE/src/scripts/colab/kick/start_line.sh" \
   "$STAGE/src/scripts/colab/ops/gcs_sync.py" "$STAGE/src/scripts/colab/w3m_fetch.py" "$B/fool/"
chmod 0755 "$B/run_train.sh" "$B/smoke_bundle.sh" "$B"/fool/*.sh
GLIBC="$(cat "$(dirname "$SO")/glibc.txt" 2> /dev/null || echo unknown)"
python3 - "$B" "$SHA" "$REV" "$KEY" "$HAVE_SO" "$GLIBC" <<'PY'
import hashlib, json, os, sys, time
root, sha, rev, key, have, glibc = sys.argv[1:7]
files = {}
for dp, _, fns in os.walk(root):
    for fn in sorted(fns):
        p = os.path.join(dp, fn)
        with open(p, "rb") as f:
            files[os.path.relpath(p, root)] = {"bytes": os.path.getsize(p), "sha256": hashlib.sha256(f.read()).hexdigest()}
m = {"bundle": os.path.basename(root), "git_sha": sha, "git_rev": rev, "aot_key": key, "aot_present": have == "1",
     "aot_target": "linux-x64 NativeAOT", "aot_glibc_max": glibc, "effects": "effects/v0.113.0",
     "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": dict(sorted(files.items()))}
json.dump(m, open(os.path.join(root, "manifest.json"), "w"), indent=1)
PY
mkdir -p "$(dirname "$OUT")"
TAR_FLAGS=(); tar --version 2> /dev/null | grep -q bsdtar && TAR_FLAGS=(--no-mac-metadata --no-xattrs --uid 0 --gid 0)
COPYFILE_DISABLE=1 tar "${TAR_FLAGS[@]}" -czf "$OUT" -C "$STAGE" "$NAME"
echo "== wrote $OUT ($(du -h "$OUT" | cut -f1), $(wc -c < "$OUT" | tr -d ' ') bytes)$([ $HAVE_SO = 1 ] || echo '  [NO .so: inspection only]')"
tar tzvf "$OUT" | awk '{printf "   %10s  %s\n", $5, $NF}'

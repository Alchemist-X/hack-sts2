#!/usr/bin/env bash
# Detached evaluation runs of the network player (python -m sts2train.fsearch_eval) on the team server.
# Same host, root, image (sts2-testbox, the train project's prebuilt venv), uid and nice as scripts/test_remote.sh;
# runs are DETACHED containers that survive the ssh session.
#
#   scripts/fsearch_remote.sh sync [REF]                 # git archive REF (default HEAD) -> <root>/fsearch-<sha7>/src
#   scripts/fsearch_remote.sh build [--cpus N] [-- PYTEST ARGS]   # dotnet build Sts2Sim.Vec (Release) + pytest (default:
#                                                   # tests/test_fsearch.py) of the train project
#   scripts/fsearch_remote.sh run NAME [--cpus N] -- <fsearch_eval arguments, no --out>
#                                                   # cwd sim/tools/train; checkpoints at /ckpt (read-only)
#                                                   # a first argument module=PKG.MOD runs that module instead
#                                                   # (it must take --threads and --out), e.g. sts2train.ei_pilot
# Official S uses --fight-search-preset S1. N uses --fight-search off --loop-breaker off.
# Use identical --seedset, --chunk and --macros in both arms. Preset parameters live in eval_settings.py.
#   scripts/fsearch_remote.sh status [NAME]              # my containers, finished games, last log lines
#   scripts/fsearch_remote.sh fetch NAME DEST            # rsync the run dir to DEST on the Mac
#   scripts/fsearch_remote.sh stop NAME                  # remove the container testbox-fsearch-NAME
#
# Layout: <root>/fsearch-<sha7>/{src,SHA,BUILD_OK,build.log,runs/NAME/} ; <root>/fsearch-latest = sha7 of the last sync.
# runs/NAME/ is the run's --out plus remote.log, remote.json, remote.exit. Containers: testbox-fsearch-NAME, label testbox_fsearch=1,
# --cpus 2 (default), --memory 8g. No keys or env files are shipped or mounted.
# sync archives a COMMITTED ref only. Integrate/commit the port before calling it.
# CPU quotas are per container; do not run more total CPUs than this session is allotted.
set -euo pipefail

SELF="${BASH_SOURCE[0]:-$0}"
IMAGE_REPO=sts2-testbox
MEM=8g
CKPT=/data/raven/hack-sts2/testbox/_shared/ckpt

r_root_of() {
  local root="$1" ref
  ref="$(cat "$root/fsearch-latest")"
  echo "$root/fsearch-$ref"
}

r_image() {
  local rr="$1" key img
  key="$( { cat "$rr/src/sim/Dockerfile.testbox"
            for p in train vec eval; do cat "$rr/src/sim/tools/$p/pyproject.toml" "$rr/src/sim/tools/$p/uv.lock"; done
          } | sha256sum | cut -c1-12)"
  img="$IMAGE_REPO:$key"
  docker image inspect "$img" > /dev/null 2>&1 || { echo "image $img missing (build it with scripts/test_remote.sh)" >&2; exit 2; }
  echo "$img"
}

r_flags() {
  local cpus="$1"
  printf '%s\n' --init --cpus "$cpus" --memory "$MEM" --memory-swap "$MEM" --user "$(id -u):$(id -g)" \
    --label testbox_fsearch=1 -e HOME=/tmp \
    -e OMP_NUM_THREADS="$cpus" -e MKL_NUM_THREADS="$cpus" -e OPENBLAS_NUM_THREADS="$cpus" \
    -e DOTNET_PROCESSOR_COUNT="$cpus" -e DOTNET_GCHeapCount="$cpus" -e DOTNET_CLI_TELEMETRY_OPTOUT=1 -e PYTHONDONTWRITEBYTECODE=1 \
    -e UV_NO_SYNC=1 -e PYTHONPATH=/src/sim/tools/train:/src/sim/tools/vec:/src/sim/tools/eval \
    -e STS2VEC_DLL=/src/sim/Sts2Sim.Vec/bin/Release/net9.0/Sts2Sim.Vec.dll
}

r_build() {
  local root="$1" cpus="$2"; shift 2
  local rr img sha7 rc; rr="$(r_root_of "$root")"; sha7="${rr##*/fsearch-}"; img="$(r_image "$rr")"
  [[ ! -e "$rr/BUILD_OK" ]] || { echo "already built; sync a new commit" >&2; exit 2; }
  local -a flags; mapfile -t flags < <(r_flags "$cpus")
  (( $# > 0 )) || set -- tests/test_fsearch.py
  set +e
  docker run --rm --name "testbox-fsearch-build-$sha7" "${flags[@]}" -v "$rr/src:/src" -v "$root/cache:/cache" \
    -e HOME=/cache/home -e DOTNET_CLI_HOME=/cache/home -e NUGET_PACKAGES=/cache/nuget -e CPUS="$cpus" \
    "$img" bash -c 'set -e; cd /src
      t=$SECONDS; nice -n 10 dotnet build sim/Sts2Sim.Vec/Sts2Sim.Vec.csproj -c Release -nologo "-m:$CPUS" -clp:Summary
      echo "==== build $((SECONDS - t)) s"; t=$SECONDS
      cd sim/tools/train
      nice -n 10 /work/sim/tools/train/.venv/bin/python -m pytest -q -p no:cacheprovider "$@" 2>&1 | tail -25
      test "${PIPESTATUS[0]}" -eq 0
      echo "==== pytest $((SECONDS - t)) s"' fsearch_remote "$@" < /dev/null 2>&1 | tee "$rr/build.log"
  rc="${PIPESTATUS[0]}"; set -e
  if (( rc == 0 )); then cp "$rr/SHA" "$rr/BUILD_OK"; echo "== build OK ($sha7)"; else echo "== build FAILED ($rc)"; fi
  return "$rc"
}

r_run() {
  local root="$1" cpus="$2" name="$3"; shift 4
  local rr img out; rr="$(r_root_of "$root")"
  [[ -f "$rr/BUILD_OK" ]] || { echo "no passing build in $rr" >&2; exit 2; }
  docker container inspect "testbox-fsearch-$name" > /dev/null 2>&1 && { echo "container testbox-fsearch-$name exists" >&2; exit 2; }
  out="$rr/runs/$name"; [[ -e "$out" ]] && { echo "$out exists" >&2; exit 2; }
  img="$(r_image "$rr")"; mkdir -p "$out"
  local -a flags; mapfile -t flags < <(r_flags "$cpus")
  python3 - "$out/remote.json" "$name" "$(cat "$rr/SHA")" "$cpus" "$img" "$@" <<'PY'
import json, sys, time
p, name, sha, cpus, img, *argv = sys.argv[1:]
preset = None
for i, arg in enumerate(argv):
    if arg.startswith("--fight-search-preset="):
        preset = arg.split("=", 1)[1]
    elif arg == "--fight-search-preset" and i + 1 < len(argv):
        preset = argv[i + 1]
json.dump({"name": name, "container": "testbox-fsearch-" + name, "repo_sha": sha, "cpus": int(cpus), "image": img,
           "preset": preset, "argv": argv, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, open(p, "w"), indent=1)
PY
  docker run -d --rm --name "testbox-fsearch-$name" "${flags[@]}" --label "testbox_fsearch.out=$out" \
    -v "$rr/src:/src:ro" -v "$out:/out" -v "$CKPT:/ckpt:ro" \
    -e FS_THREADS="$cpus" "$img" bash -c 'cd /src/sim/tools/train; t0=$(date +%s)
      mod=sts2train.fsearch_eval; case "${1:-}" in module=*) mod="${1#module=}"; shift ;; esac
      nice -n 10 /work/sim/tools/train/.venv/bin/python -m "$mod" "$@" --threads "$FS_THREADS" --out /out/run > /out/remote.log 2>&1
      rc=$?; echo "$rc $(( $(date +%s) - t0 ))" > /out/remote.exit; exit $rc' fsearch_remote "$@" < /dev/null > /dev/null
  echo "== started testbox-fsearch-$name: $cpus CPUs, out $out"
}

r_status() {
  local root="$1" name="${2:-}" d n rr; rr="$(r_root_of "$root")"
  echo "== load $(cut -d' ' -f1-3 /proc/loadavg); containers:"
  docker ps -a --filter label=testbox_fsearch=1 --format '  {{.Names}}  {{.Status}}' | sort
  local -a dirs
  if [[ -n "$name" ]]; then dirs=("$rr/runs/$name"); else mapfile -t dirs < <(ls -dt "$rr"/runs/* 2> /dev/null || true); fi
  for d in "${dirs[@]}"; do
    n="$(find "$d/run/games" -name '*.summary.json' 2> /dev/null | wc -l)"
    echo "== ${d##*/}: $n games, exit: $(cat "$d/remote.exit" 2> /dev/null || echo running)"
    [[ -n "$name" ]] && tail -n 6 "$d/remote.log" 2> /dev/null | sed 's/^/   | /'
  done
  return 0
}

remote_main() {
  local cmd="$1" root="$2"; shift 2
  case "$cmd" in
    build) r_build "$root" "$@" ;;
    run) r_run "$root" "$@" ;;
    status) r_status "$root" "$@" ;;
    dir) echo "$(r_root_of "$root")/runs/$1" ;;
    stop) docker rm -f "testbox-fsearch-$1" ;;
    *) echo "unknown remote command $cmd" >&2; exit 2 ;;
  esac
}

if [[ "${1:-}" == --remote ]]; then shift; remote_main "$@"; exit $?; fi

HOST="${TESTBOX_HOST:-raven}"
ROOT="${TESTBOX_ROOT:-/data/raven/hack-sts2/testbox}"
TOP="$(git rev-parse --show-toplevel)"
remote() { ssh "$HOST" "bash -c $(printf '%q' "$(cat "$SELF")") fsearch_remote --remote $(printf '%q ' "$@")"; }

cmd="${1:-}"; [[ $# -gt 0 ]] && shift
case "$cmd" in
  sync)
    REV="$(git -C "$TOP" rev-parse --verify "${1:-HEAD}^{commit}")"; S7="${REV:0:7}"; RR="$ROOT/fsearch-$S7"
    git -C "$TOP" archive --format=tar.gz "$REV" | ssh "$HOST" "set -e; test ! -e '$RR/src'; mkdir -p '$RR/src'; tar xzf - -C '$RR/src'; echo '$REV' > '$RR/SHA'; echo '$S7' > '$ROOT/fsearch-latest'"
    echo "== synced $S7 -> $HOST:$RR"
    ;;
  build)
    CPUS=2
    while (( $# > 0 )); do case "$1" in --cpus) CPUS="$2"; shift 2 ;; --) shift; break ;; *) break ;; esac; done
    [[ "$CPUS" =~ ^[1-9][0-9]*$ ]] || exit 2
    remote build "$ROOT" "$CPUS" "$@"
    ;;
  run)
    NAME="$1"; shift; [[ "$NAME" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || exit 2; CPUS=2
    while (( $# > 0 )); do case "$1" in --cpus) CPUS="$2"; shift 2 ;; --) shift; break ;;
      *) echo "run: options before '--'" >&2; exit 2 ;; esac; done
    [[ "$CPUS" =~ ^[1-9][0-9]*$ ]] || { echo "cpus must be a positive integer" >&2; exit 2; }
    remote run "$ROOT" "$CPUS" "$NAME" -- "$@"
    ;;
  status) remote status "$ROOT" "$@" ;;
  fetch)
    NAME="$1"; [[ "$NAME" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || exit 2; DEST="$2"; SRC="$(remote dir "$ROOT" "$NAME")"; mkdir -p "$DEST"
    rsync -rt "$HOST:$SRC/" "$DEST/"
    ;;
  stop) [[ "$1" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || exit 2; remote stop "$ROOT" "$1" ;;
  *) sed -n '2,/^set -euo/p' "$SELF" | sed '$d' ;;
esac

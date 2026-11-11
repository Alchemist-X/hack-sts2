#!/bin/bash
# k20_rewind.sh check T | stop T LR_MAIN "TAIL_LRS" [TAIL_HOURS] | start | halt | restore     (runs ON the Colab VM)
#
# Operator tool for the k20-kick run: take the run back to update T and continue it with another learning rate.
#   check T                 read-only: what is running, which checkpoints exist, the spec's rates
#   stop T LR "TAIL_LRS" [TAIL_HOURS]
#                           stop the launcher and the chain with SIGKILL (so neither prints a terminal ": done" line
#                           nor writes final/ABORTED: the Tokyo keepalive stops the runtime on a ": done" last line),
#                           stop the trainer (SIGTERM, it writes a checkpoint), move every checkpoint and eval folder
#                           written after update T to /content/sts2/branch-lr3e-4/ (plus a copy of the logs), make
#                           checkpoints/ckpt-<T>.pt the newest rotating checkpoint (copied from pinned-<T>.pt when it
#                           was pruned), set status.json's update to T, write LR_MAIN / TAIL_LRS (/ TAIL_HOURS) into line.env
#                           (backup line.env.pre-rewind) and check that the spec still has every key the chain needs
#   start                   start the chain again through start_line.sh with SKIP_INSTALL=1
#   halt                    the stop of the launcher, chain and trainer only (no file changes)
#   restore                 undo `stop`: move the archived checkpoints / evals / logs / spec back
# The trainer itself drops the log rows after the checkpoint it resumes from (JsonlWriter keep_upto), `--resume auto`
# takes the highest ckpt-<N>.pt, and a pinned-<N>.pt of the new branch overwrites an old one of the same number.
# Every command ends with one line: REWIND-<CMD>-OK or REWIND-ABORT. STS_ROOT overrides /content/sts2 (tests).
set -u
CMD=${1:-}; STS=${STS_ROOT:-/content/sts2}; RUN=$STS/runs/k20-kick; SPEC=$STS/line.env; LOG=$RUN.chain.log
PIDF=$RUN.trainer.pid; CK=$RUN/checkpoints; ARCH=$STS/branch-lr3e-4
say() { echo "$(date -u '+%F %T') rewind[$CMD]: $*"; }
die() { say "ABORT: $*"; echo "REWIND-ABORT"; exit 1; }
upd() {
  python3 -I -c 'import json, sys
try:
    print(int(json.load(open(sys.argv[1])).get("update") or 0))
except Exception:
    print(-1)' "$RUN/status.json"
}
chain_alive() { pgrep -f 'bash kick_go[.]sh' > /dev/null || pgrep -f 'kick/kick_chain[.]sh' > /dev/null; }
trainer_alive() { pgrep -f 'sts2train[.]cli train' > /dev/null; }
spec_ok() {   # the keys kick_chain.sh refuses to start without (it would end with a ": done" line)
  ( set +u; WANT_RUN=$RUN; . "$SPEC" > /dev/null 2>&1 || exit 1
    for k in BUNDLE RUN TEACHER DEADLINE_EPOCH KICK_COEF KICK_VALUE_COEF KICK_HOLD KICK_ANNEAL LR_MAIN TAIL_LRS; do
      eval "v=\${$k:-}"; [ -n "$v" ] || { echo "spec lacks $k"; exit 1; }
    done
    echo "$DEADLINE_EPOCH" | grep -Eq '^[0-9]{10}$' || { echo "DEADLINE_EPOCH '$DEADLINE_EPOCH' is not a UNIX time"; exit 1; }
    [ -d "$BUNDLE" ] && [ -f "$TEACHER" ] && [ "${RUN%/}" = "$WANT_RUN" ] || { echo "BUNDLE / TEACHER / RUN wrong"; exit 1; }
    for r in $LR_MAIN $TAIL_LRS; do echo "$r" | grep -Eq '^[0-9.]+e-[0-9]+$' || { echo "rate '$r' is not like 1e-4"; exit 1; }; done
    [ -z "${TAIL_HOURS:-}" ] || echo "$TAIL_HOURS" | grep -Eq '^[0-9]+(\.[0-9]+)?$' || { echo "TAIL_HOURS '$TAIL_HOURS' is not a number"; exit 1; }
  )
}
halt_all() {   # launcher + chain: SIGKILL (no EXIT trap, no fallback line); trainer: SIGTERM, then SIGKILL after 150 s
  say "SIGKILL to the launcher and the chain (no terminal line, no ABORTED marker)"
  pkill -KILL -f 'bash kick_go[.]sh|kick/kick_chain[.]sh'
  echo "$(date -u '+%F %T') kick-k20: operator stop in progress" >> "$LOG"
  sleep 1
  if chain_alive; then pkill -KILL -f 'bash kick_go[.]sh|kick/kick_chain[.]sh'; sleep 1; fi
  chain_alive && die "the chain is still alive"
  local p i=0; p=$(cat "$PIDF" 2>/dev/null || true)
  if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
    say "SIGTERM to the trainer's process group $p (it writes a checkpoint and exits)"
    kill -TERM -- "-$p" 2>/dev/null || kill -TERM "$p" 2>/dev/null
  elif trainer_alive; then
    say "no live pid in $PIDF: SIGTERM by name"; pkill -TERM -f 'sts2train[.]cli train'
  fi
  while trainer_alive && [ $i -lt 75 ]; do sleep 2; i=$((i + 1)); done
  if trainer_alive; then say "trainer alive after 150 s: SIGKILL"; pkill -KILL -f 'sts2train[.]cli train'; sleep 3; fi
  trainer_alive && die "a trainer process is still alive"
  rm -f "$PIDF" "$RUN.wd_killed"
  echo "$(date -u '+%F %T') kick-k20: operator stop: chain and trainer stopped at update $(upd)" >> "$LOG"
  say "stopped at status update $(upd) after $((i * 2)) s; GPU memory in use: $(nvidia-smi --query-gpu=memory.used --format=csv,noheader 2>/dev/null | head -n 1)"
  if tail -n 1 "$LOG" | grep -q ': done$'; then die "the chain log ends in a done line"; fi
}

case "$CMD" in
check)
  T=${2:?target update}; T7=$(printf '%07d' "$T")
  [ -d "$RUN" ] && [ -f "$SPEC" ] || die "no run directory or spec"
  [ -f "$CK/pinned-$T7.pt" ] || [ -f "$CK/ckpt-$T7.pt" ] || die "no checkpoint for update $T under $CK"
  e=$(spec_ok) || die "spec: $e"
  say "launcher: $(pgrep -af 'bash kick_go[.]sh' | head -n 1)"
  say "chain processes: $(pgrep -f 'kick/kick_chain[.]sh' | wc -l), trainer processes: $(pgrep -f 'sts2train[.]cli train' | wc -l), pid file: $(cat "$PIDF" 2>/dev/null || echo none), gcs_sync: $(pgrep -f 'gcs_sync[.]py' | wc -l)"
  say "status update $(upd); spec: $(grep -E '^(LR_MAIN|TAIL_LRS|TAIL_HOURS|DEADLINE_EPOCH|KICK_HOLD|KICK_ANNEAL|WARMUP)=' "$SPEC" | tr '\n' ' ')"
  ls -la "$CK" | sed 's/^/  /'
  say "eval folders: $(ls "$RUN/evals" | tr '\n' ' ')"
  say "disk: $(df -h /content | tail -n 1)"
  say "chain log tail: $(tail -n 1 "$LOG")"
  [ -e "$ARCH" ] && say "NOTE: $ARCH exists already (stop refuses)"
  echo "REWIND-CHECK-OK" ;;

stop)
  T=${2:?target update}; LR=${3:?LR_MAIN}; TL=${4:?TAIL_LRS}; TH=${5:-}; T7=$(printf '%07d' "$T")
  [ -z "$TH" ] || echo "$TH" | grep -Eq '^[0-9]+(\.[0-9]+)?$' || die "TAIL_HOURS '$TH' is not a number"
  [ -d "$RUN" ] && [ -f "$SPEC" ] || die "no run directory or spec"
  [ -f "$CK/pinned-$T7.pt" ] || [ -f "$CK/ckpt-$T7.pt" ] || die "no checkpoint for update $T under $CK"
  [ -e "$ARCH" ] && die "$ARCH exists: a rewind was done before (move it away first)"
  for r in $LR $TL; do echo "$r" | grep -Eq '^[0-9.]+e-[0-9]+$' || die "rate '$r' is not like 1e-4"; done
  halt_all
  python3 -I - "$RUN" "$ARCH" "$T" <<'PY' || die "the file surgery failed"
import json, os, re, shutil, sys
run, arch, T = sys.argv[1], sys.argv[2], int(sys.argv[3])
ck, ev = os.path.join(run, "checkpoints"), os.path.join(run, "evals")
os.makedirs(os.path.join(arch, "checkpoints")); os.makedirs(os.path.join(arch, "evals"))
for n in ("metrics.jsonl", "evals.jsonl", "episodes.jsonl", "cycles.jsonl", "status.json", "config.json", "train.log",
          "summary.json", "line.env"):
    p = os.path.join(run, n)
    if os.path.isfile(p):
        shutil.copy2(p, os.path.join(arch, n))
moved = []
for f in sorted(os.listdir(ck)):
    m = re.match(r"^(ckpt|pinned)-(\d+)\.pt$", f)
    if m and int(m.group(2)) > T:
        shutil.move(os.path.join(ck, f), os.path.join(arch, "checkpoints", f)); moved.append(f)
    elif f.endswith(".tmp"):
        os.remove(os.path.join(ck, f)); moved.append("removed " + f)
for d in sorted(os.listdir(ev)) if os.path.isdir(ev) else []:
    m = re.match(r"^u(\d+)$", d)
    if m and int(m.group(1)) > T:
        shutil.move(os.path.join(ev, d), os.path.join(arch, "evals", d)); moved.append("evals/" + d)
ckt, pin = os.path.join(ck, "ckpt-%07d.pt" % T), os.path.join(ck, "pinned-%07d.pt" % T)
if not os.path.isfile(ckt):
    tmp = ckt + ".tmp"; shutil.copyfile(pin, tmp); os.replace(tmp, ckt); moved.append("copied pinned -> " + os.path.basename(ckt))
sp = os.path.join(run, "status.json"); st = json.load(open(sp))
st.update({"update": T, "state": "rewound", "stop_reason": "operator rewind to update %d" % T})
tmp = sp + ".tmp"
with open(tmp, "w") as f:
    json.dump(st, f, indent=1); f.write("\n")
os.replace(tmp, sp)
nums = sorted(int(m.group(1)) for m in (re.match(r"^ckpt-(\d+)\.pt$", f) for f in os.listdir(ck)) if m)
left = sorted(f for f in os.listdir(ck) if re.match(r"^(ckpt|pinned)-(\d+)\.pt$", f) and int(re.findall(r"\d+", f)[0]) > T)
print("moved:", ", ".join(moved)); print("rotating checkpoints now:", nums)
assert nums and nums[-1] == T, "the newest rotating checkpoint is not the target"
assert not left, "checkpoints after the target are still there: %s" % left
PY
  python3 -I - "$SPEC" "$LR" "$TL" "$TH" <<'PY' || die "the spec edit failed"
import os, re, shutil, sys
spec, lr, tl, th = sys.argv[1:5]
if not os.path.exists(spec + ".pre-rewind"):
    shutil.copy2(spec, spec + ".pre-rewind")
s = open(spec).read()
def setk(s, k, v):
    line = "%s=%s" % (k, v)
    if re.search(r"(?m)^%s=.*$" % k, s):
        return re.sub(r"(?m)^%s=.*$" % k, lambda m: line, s)
    return s.rstrip("\n") + "\n" + line + "\n"
s = setk(s, "LR_MAIN", lr); s = setk(s, "TAIL_LRS", '"%s"' % tl)
if th:
    s = setk(s, "TAIL_HOURS", th)
tmp = spec + ".tmp"
with open(tmp, "w") as f:
    f.write(s)
os.replace(tmp, spec)
PY
  e=$(spec_ok) || { cp -p "$SPEC.pre-rewind" "$SPEC"; die "the edited spec is not usable ($e): restored the old spec"; }
  say "spec now: $(grep -E '^(LR_MAIN|TAIL_LRS|TAIL_HOURS)=' "$SPEC" | tr '\n' ' ')"
  say "status update now $(upd); checkpoints:"; ls -la "$CK" | sed 's/^/  /'
  echo "REWIND-STOP-OK" ;;

start)
  chain_alive && die "a chain is already running"
  trainer_alive && die "a trainer is running"
  e=$(spec_ok) || die "spec: $e"
  if tail -n 1 "$LOG" 2>/dev/null | grep -q ': done$'; then die "the chain log ends in a done line"; fi
  cd "$STS" || die "cd $STS"
  SKIP_INSTALL=1 bash "$STS/start_line.sh" kick_go.sh "$LOG"
  chain_alive || die "the chain did not start"
  echo "REWIND-START-OK" ;;

halt)
  halt_all
  echo "REWIND-HALT-OK" ;;

restore)
  chain_alive && die "a chain is running"
  trainer_alive && die "a trainer is running"
  [ -d "$ARCH" ] || die "no $ARCH"
  for f in "$ARCH"/checkpoints/*.pt; do [ -f "$f" ] && mv -f "$f" "$CK/"; done
  for d in "$ARCH"/evals/u*; do [ -d "$d" ] && { rm -rf "$RUN/evals/${d##*/}"; mv "$d" "$RUN/evals/"; }; done
  for f in metrics.jsonl evals.jsonl episodes.jsonl cycles.jsonl status.json; do [ -f "$ARCH/$f" ] && cp -p "$ARCH/$f" "$RUN/$f"; done
  [ -f "$SPEC.pre-rewind" ] && cp -p "$SPEC.pre-rewind" "$SPEC"
  mv "$ARCH" "$ARCH.restored-$(date -u +%H%M%S)"
  say "restored: status update $(upd), spec $(grep -E '^(LR_MAIN|TAIL_LRS)=' "$SPEC" | tr '\n' ' ')"
  echo "REWIND-RESTORE-OK" ;;

*) echo "usage: k20_rewind.sh check T | stop T LR_MAIN \"TAIL_LRS\" [TAIL_HOURS] | start | halt | restore"; exit 2 ;;
esac

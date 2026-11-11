#!/bin/bash
# kick_provision.sh SUBCOMMAND SESSION [ARGS]   (runs on the Mac; README.md in this directory)
#
# Order: new -> keepalive -> stage -> smoke -> start (-> status, kick_wait.sh). keepalive comes right after new: a GPU
# runtime is reclaimed ~20 min after the last KERNEL activity and ssh / scp do not count, so the Tokyo pinger must be
# registered before the long stage / smoke steps (its row points at the chain log, which does not exist yet: the
# pinger then sees an empty last line and never stops the runtime early). stage, smoke and start refuse to run while
# the Tokyo row is missing (NO_KEEPALIVE_CHECK=1 skips that check); smoke also pings the kernel itself every 5 min.
#
#   new SESSION                    create the Colab A100 runtime SESSION (refused when the name exists; `colab new`
#                                  retried every 60 s, up to 30 tries), record its creation time in the state file,
#                                  add the `Host colab-SESSION` block to the kick ssh config
#   stage SESSION BUNDLE.tar.gz    one scp of a stage tarball (bundle, scripts/colab/kick/*, kick_report.py, gcs_sync.py,
#                                  gcs_pull.py, w3m_fetch.py, start_line.sh, kick_go.sh, line.env) + the bucket key;
#                                  extract under /content/sts2, unpack the bundle, fetch the teacher checkpoint from the
#                                  bucket (sha256 + size printed); line.env gets DEADLINE_EPOCH = creation + TRAIN_HOURS h
#   smoke SESSION [--compile off|default]   the 12-update smoke run <RUN_NAME>-smoke (kick on), detached on the VM,
#                                  polled every 60 s from here (kernel ping every 5 min); prints the timing / memory /
#                                  kick / compile summary
#   start SESSION                  start the chain through start_line.sh (log /content/sts2/runs/<RUN_NAME>.chain.log)
#   keepalive SESSION              copy ~/.config/colab-cli/sessions.json to the Tokyo VM and register
#                                  "SESSION /content/sts2/runs/<RUN_NAME>.chain.log" in ~/sts2keep/sessions.txt there
#   status SESSION                 one ssh: chain log tail, status.json summary, last metrics row
#
# Every step is idempotent and prints what it does. Remote-call rules (ops README (d), r11-infra a.3): every ssh / scp
# / gcloud call runs under `perl -e 'alarm N; exec @ARGV'`; no sleep inside an ssh (local sleeps between short ssh
# calls instead); daemons start with setsid nohup ... < /dev/null > log 2>&1 &; no `pkill -f` pattern that could match
# the ssh's own command line (bracketed patterns only); and NEVER an ssh / scp to SESSION before `colab sessions`
# lists it (an ssh to a missing name makes the proxy create a billing CPU ghost session under that name). A remote
# command that checks for a running chain with pgrep must not contain the literal script name itself: Linux pgrep -f
# matches the ssh's own `bash -c` (the start_line.sh lesson of 2026-11-06); the smoke launch names it through $C.
# (`print-remote smoke [off|default]` prints the smoke launch command for the stub test; KICK_VM overrides /content/sts2.)
#
# Env: RUN_NAME (k20-kick), TRAIN_HOURS (23.0: training stops at creation + TRAIN_HOURS; the runtime dies at 24 h),
# COLAB (~/.local/bin/colab), KICK_OPS_DIR (~/.config/sts2train/kick: state files + ssh_config), KEY (bucket key,
# ~/.config/sts2train/gcs-sts2-ckpt.json, never printed), BUCKET, TEACHER_BLOB
# (runs/w11-w20a/checkpoints/pinned-0013164.pt); the line.env values KICK_COEF (1.0) KICK_VALUE_COEF (0.5)
# KICK_HOLD (500) KICK_ANNEAL (1000) LR_MAIN (3e-4) WARMUP ("20:3e-5 60:1e-4") TAIL_HOURS (3.0)
# TAIL_LRS ("1.5e-4 7.5e-5 3e-5") TAG (k20) EXTRA ("") MODEL ("--d-model 384 --state-dim 768 --depth 8 --heads 8
# --ff-mult 4") PREFIX (K20); SMOKE_WAIT_MIN (80).
set -u
CMD=${1:-}; S=${2:-}
[ -n "$CMD" ] && [ -n "$S" ] || { sed -n '2,20p' "$0"; exit 2; }
shift 2
RUN_NAME=${RUN_NAME:-k20-kick}; TRAIN_HOURS=${TRAIN_HOURS:-23.0}
COLAB=${COLAB:-$HOME/.local/bin/colab}
OPS=${KICK_OPS_DIR:-$HOME/.config/sts2train/kick}; mkdir -p "$OPS"
STATE=$OPS/$S.state; CFG=$OPS/ssh_config
KEY=${KEY:-$HOME/.config/sts2train/gcs-sts2-ckpt.json}
BUCKET=${BUCKET:-gomoku-zero-20260816-ai-sts2train}
TEACHER_BLOB=${TEACHER_BLOB:-runs/w11-w20a/checkpoints/pinned-0013164.pt}
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; REPO="$(cd "$HERE/../../.." && pwd)"
VM=${KICK_VM:-/content/sts2}; H=colab-$S; RUN=$VM/runs/$RUN_NAME; LOG=$VM/runs/$RUN_NAME.chain.log
TEACHER=$VM/teacher/${TEACHER_BLOB##*/}
TVM=instance-tokyo-0701-predict-raven; TPROJ=(--project project-a1c77ca6-822b-4f49-916 --zone asia-northeast1-b)

A() { perl -e 'alarm shift; exec @ARGV' "$@"; }
say() { echo "$(date '+%F %T') kick-provision[$CMD $S]: $*"; }
die() { say "$*"; exit 1; }
line_of() { A 120 "$COLAB" --auth=adc sessions 2>/dev/null | grep "^\[$S\]"; }
guard() {   # SESSION must be listed (and not a CPU session) before any ssh / scp
  local l; l=$(line_of) || die "$S is not listed by 'colab sessions': no ssh/scp (it would create a ghost CPU session)"
  echo "$l" | grep -q "Hardware: CPU" && die "$S is listed as a CPU session ($l): refusing"
  [ -f "$CFG" ] && grep -q "^Host $H\$" "$CFG" || die "no 'Host $H' in $CFG (run: $0 new $S, or add it by hand)"
  return 0
}
R() { A "$1" ssh -F "$CFG" "$H" "$2" < /dev/null; }   # TIMEOUT_S COMMAND: one guarded-by-caller ssh
created() { [ -f "$STATE" ] && sed -n 's/^CREATED=//p' "$STATE" | tail -1; }
tokyo_check() {   # the Tokyo keepalive must ping SESSION before the long steps (README: new -> keepalive -> stage ...)
  [ "${NO_KEEPALIVE_CHECK:-0}" = 1 ] && { say "NO_KEEPALIVE_CHECK=1: not checking the Tokyo keepalive row"; return 0; }
  local o
  o=$(A 180 gcloud compute ssh "$TVM" "${TPROJ[@]}" --command "grep '^$S ' ~/sts2keep/sessions.txt && test -f ~/sts2keep/RUN && pgrep -f '[c]olab_keepalive' > /dev/null && echo KEEPALIVE-OK" < /dev/null 2>/dev/null)
  echo "$o" | grep -q KEEPALIVE-OK \
    || die "the Tokyo keepalive does not ping $S (no row in ~/sts2keep/sessions.txt, or the loop is not running): run '$0 keepalive $S' first (or NO_KEEPALIVE_CHECK=1)"
  say "Tokyo keepalive pings $S: $(echo "$o" | grep "^$S " | head -1)"
}
kping() {   # one kernel activity (colab exec) from here; SESSION must be guarded first
  printf 'print("ping-ok")\n' | A 120 "$COLAB" --auth=adc exec -s "$S" --timeout 60 2>&1 | grep -q ping-ok
}
smoke_remote() {   # COMPILE: the remote smoke check-and-launch (the script name only through $C: see the header)
  echo "cd $VM && test -f line.env || { echo no line.env: stage first; exit 3; }; C=kick_chain.sh; if pgrep -f 'bash kick_go[.]sh' > /dev/null || pgrep -f 'kick/kick_chain[.]sh' > /dev/null; then echo CHAIN-OR-SMOKE-RUNNING; exit 3; fi; (setsid nohup bash kick/\$C line.env --smoke $1 > $VM/runs/$RUN_NAME-smoke.chain.log 2>&1 < /dev/null &); echo smoke started, log $VM/runs/$RUN_NAME-smoke.chain.log"
}

case "$CMD" in
print-remote)   # S is the remote command's name here
  [ "$S" = smoke ] || die "print-remote knows only: smoke"
  smoke_remote "${1:-default}"; exit 0 ;;
# -------------------------------------------------------------------------------------------------------- new
new)
  if l=$(line_of); then die "$S already exists ($l): refusing (pick another name, or stage the existing one)"; fi
  ok=0
  for try in $(seq 1 30); do
    t=$(date +%s)
    say "colab new --gpu A100 -s $S (try $try/30)"
    A 600 "$COLAB" --auth=adc new --gpu A100 -s "$S" 2>&1 | grep -v "gcloud auth\|--scopes" | tail -3
    if l=$(line_of); then
      echo "$l"
      echo "$l" | grep -q "Hardware: CPU" && die "$S came up as a CPU session: stop it by hand ('colab --auth=adc stop -s $S')"
      ok=1; break
    fi
    say "not listed yet: retrying in 60 s"; sleep 60
  done
  [ $ok = 1 ] || die "no A100 after 30 tries"
  { echo "SESSION=$S"; echo "CREATED=$t"; echo "RUN_NAME=$RUN_NAME"; } > "$STATE"
  say "created; creation time $(date -r "$t" '+%F %T %Z') (epoch $t, taken just before the successful call, so the deadline errs early) -> $STATE"
  if ! grep -q "^Host $H\$" "$CFG" 2>/dev/null; then
    cat >> "$CFG" <<EOF
Host $H
  User root
  ProxyCommand $COLAB --auth=adc ssh --proxy-mode -s $S
  StrictHostKeyChecking no
  UserKnownHostsFile /dev/null
  LogLevel ERROR
  ServerAliveInterval 30
  ConnectTimeout 60
EOF
    say "added Host $H to $CFG"
  fi
  ;;
# -------------------------------------------------------------------------------------------------------- stage
stage)
  BT=${1:-}; [ -f "$BT" ] || die "usage: $0 stage $S BUNDLE.tar.gz (no file '$BT')"
  [ -f "$KEY" ] || die "bucket key $KEY missing"
  [ "$(basename "$KEY")" = gcs-sts2-ckpt.json ] || die "the key file must be named gcs-sts2-ckpt.json (kick_chain.sh reads $VM/gcs-sts2-ckpt.json)"
  C=$(created); [ -n "$C" ] || die "no creation time in $STATE (run '$0 new $S' first, or write CREATED=<epoch> there)"
  BN=$(basename "$BT"); BD=${BN%.tar.gz}
  DL=$(awk -v c="$C" -v h="$TRAIN_HOURS" 'BEGIN { printf "%d", c + h * 3600 }')
  guard
  tokyo_check
  T=$(mktemp -d "${TMPDIR:-/tmp}/kick-stage.XXXXXX"); trap 'rm -rf "$T"' EXIT
  mkdir -p "$T/s/kick"
  cp "$HERE"/*.sh "$HERE"/*.py "$HERE/README.md" "$T/s/kick/"
  cp "$REPO/scripts/analysis/kick_report.py" "$T/s/kick/"
  cp "$REPO/scripts/colab/ops/gcs_sync.py" "$REPO/scripts/colab/ops/gcs_pull.py" "$REPO/scripts/colab/w3m_fetch.py" \
     "$HERE/start_line.sh" "$HERE/kick_go.sh" "$T/s/"
  cp "$BT" "$T/s/"
  cat > "$T/s/line.env" <<EOF
# line.env of $RUN_NAME on $S, written by kick_provision.sh stage at $(date -u '+%F %T') UTC
BUNDLE=$VM/$BD
RUN=$RUN
TEACHER=$TEACHER
DEADLINE_EPOCH=$DL
KICK_COEF=${KICK_COEF:-1.0}
KICK_VALUE_COEF=${KICK_VALUE_COEF:-0.5}
KICK_HOLD=${KICK_HOLD:-500}
KICK_ANNEAL=${KICK_ANNEAL:-1000}
LR_MAIN=${LR_MAIN:-3e-4}
WARMUP="${WARMUP:-20:3e-5 60:1e-4}"
TAIL_HOURS=${TAIL_HOURS:-3.0}
TAIL_LRS="${TAIL_LRS:-1.5e-4 7.5e-5 3e-5}"
TAG=${TAG:-k20}
REPORT=$VM/kick/kick_report.py
EXTRA="${EXTRA:-}"
MODEL="${MODEL:---d-model 384 --state-dim 768 --depth 8 --heads 8 --ff-mult 4}"
PREFIX=${PREFIX:-K20}
EOF
  say "line.env: DEADLINE_EPOCH $DL = $(date -r "$DL" '+%F %T %Z') (creation + $TRAIN_HOURS h)"
  sed 's/^/    /' "$T/s/line.env"
  tar czf "$T/kick-stage.tgz" -C "$T/s" .
  say "stage tarball $(du -h "$T/kick-stage.tgz" | cut -f1)"
  R 300 "if pgrep -f 'bash kick_go[.]sh' > /dev/null || pgrep -f 'kick/kick_chain[.]sh' > /dev/null; then echo CHAIN-RUNNING; exit 3; fi; mkdir -p $VM/runs $VM/teacher" \
    || die "the chain is running on $S (or the ssh failed): not overwriting its scripts"
  A 900 scp -q -F "$CFG" "$T/kick-stage.tgz" "$KEY" "$H:$VM/" < /dev/null || die "scp failed"
  say "extract, unpack the bundle, fetch the teacher"
  R 1200 "cd $VM && chmod 600 $(basename "$KEY") && tar xzf kick-stage.tgz && tar xzf $BN && test -f $BD/run_train.sh && chmod +x kick/*.sh && echo bundle $VM/$BD ok \
    && ( [ -s $TEACHER ] || python3 w3m_fetch.py --key $(basename "$KEY") --bucket $BUCKET --blob $TEACHER_BLOB --dest $TEACHER --wait 600 ) \
    && echo teacher \$(stat -c %s $TEACHER) bytes sha256 \$(sha256sum $TEACHER | cut -d' ' -f1) \
    && nproc && nvidia-smi --query-gpu=name,memory.total --format=csv,noheader && df -h /content | tail -1" \
    || die "remote extract / teacher fetch failed"
  say "staged"
  ;;
# -------------------------------------------------------------------------------------------------------- smoke
smoke)
  COMP=default
  [ "${1:-}" = --compile ] && COMP=${2:-default}
  case "$COMP" in off|default) ;; *) die "--compile takes off or default" ;; esac
  SLOG=$VM/runs/$RUN_NAME-smoke.chain.log
  guard
  tokyo_check
  R 120 "$(smoke_remote "$COMP")" || die "smoke not started"
  t0=$(date +%s); W=$(( ${SMOKE_WAIT_MIN:-80} * 60 )); tp=$t0
  while :; do
    sleep 60
    guard
    if [ $(( $(date +%s) - tp )) -ge 300 ]; then   # belt and braces next to the Tokyo pinger
      if kping; then tp=$(date +%s); else say "kernel ping failed (retried next minute)"; fi
    fi
    last=$(R 90 "tail -n 1 $SLOG" 2>/dev/null)
    say "$(( ($(date +%s) - t0) / 60 )) min: ${last:0:160}"
    echo "$last" | grep -q ": done$" && break
    if [ $(( $(date +%s) - t0 )) -gt "$W" ]; then
      say "no end after ${SMOKE_WAIT_MIN:-80} min: stopping the smoke"
      R 120 "pkill -f 'kick_chain[.]sh line.env --smoke'; pkill -f '[r]uns/$RUN_NAME-smoke '; echo stopped" ; break
    fi
  done
  guard
  R 120 "cat $SLOG; echo '--- train.log (last 5) ---'; tail -n 5 $RUN-smoke/train.log 2>/dev/null; echo '--- processes left ---'; pgrep -af '[k]ick_chain[.]sh|[r]uns/$RUN_NAME-smoke' || echo none"
  ;;
# -------------------------------------------------------------------------------------------------------- start
start)
  guard
  tokyo_check
  R 120 "cd $VM && test -f line.env && test -f kick_go.sh || { echo not staged; exit 3; }; if pgrep -f 'kick_chain[.]sh line.env --smoke' > /dev/null; then echo SMOKE-RUNNING; exit 3; fi; bash $VM/start_line.sh kick_go.sh $LOG" \
    || die "start failed"
  sleep 20; guard
  R 60 "head -n 5 $LOG; echo ...; tail -n 2 $LOG; pgrep -af 'bash kick_go[.]sh'"
  ;;
# -------------------------------------------------------------------------------------------------------- keepalive
keepalive)
  line_of > /dev/null || die "$S is not listed by 'colab sessions': not registering it"
  say "copy ~/.config/colab-cli/sessions.json to $TVM (session names are client-local; the keepalive pings by name)"
  A 180 gcloud compute scp "$HOME/.config/colab-cli/sessions.json" "$TVM:~/.config/colab-cli/sessions.json" "${TPROJ[@]}" \
    < /dev/null 2>&1 | grep -v "^Warning\|^Updating\|^Existing\|^Enter\|^$" | tail -2
  say "register '$S $LOG' in ~/sts2keep/sessions.txt"
  A 180 gcloud compute ssh "$TVM" "${TPROJ[@]}" --command "if grep -q '^$S ' ~/sts2keep/sessions.txt; then echo 'row present:'; grep '^$S ' ~/sts2keep/sessions.txt; else echo '$S $LOG' >> ~/sts2keep/sessions.txt; echo 'row added'; fi; echo '--- sessions.txt'; cat ~/sts2keep/sessions.txt; echo '--- keepalive.log (tail)'; tail -n 8 ~/sts2keep/keepalive.log; test -f ~/sts2keep/RUN && echo 'RUN flag present' || echo 'WARNING: ~/sts2keep/RUN missing: the keepalive loop is not running'; pgrep -af '[c]olab_keepalive' || echo 'WARNING: no colab_keepalive process'" \
    < /dev/null 2>&1 | grep -v "^Warning\|^Updating\|^Existing\|^Enter\|^$"
  ;;
# -------------------------------------------------------------------------------------------------------- status
status)
  guard
  R 90 "tail -n 12 $LOG 2>/dev/null || echo 'no chain log $LOG'; python3 -I $VM/kick/kick_status.py $RUN; nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader"
  C=$(created); [ -n "$C" ] && say "runtime age $(( ($(date +%s) - C) / 60 )) min of 1440"
  ;;
*) sed -n '2,20p' "$0"; exit 2 ;;
esac

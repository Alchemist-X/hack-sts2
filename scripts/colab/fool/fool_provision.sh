#!/bin/bash
# fool_provision.sh [--dry-run] SUBCOMMAND SESSION [ARGS]   (runs on the Mac; docs/fool-run-plan-2026-11-14.md)
#
# Order: new -> keepalive -> stage -> start (-> status). The Mac is needed only for these few minutes: after `start`
# the chain on the VM runs stage 0, the training and the final stage by itself, writes its status / alerts / results
# to the bucket, and its last line (": done") makes the Tokyo keepalive stop the runtime.
#
#   new SESSION            create the Colab A100 runtime (refused when the name exists, or when `colab sessions` already
#                          lists MAX_SESSIONS (2) sessions: never more than two machines; retried every 60 s, at most 30
#                          tries); its creation time (taken just BEFORE the successful call, so every deadline errs
#                          early) goes to the state file; adds `Host colab-SESSION` to the ssh config
#   keepalive SESSION      register "SESSION <chain log>" with the Tokyo keepalive (pings the kernel every 5 min, stops
#                          the runtime when the chain log ends in ": done"); must follow `new` at once. Only SESSION's
#                          entry of the Mac's colab-cli sessions.json is merged into the VM's (fool_sessions_merge.py,
#                          atomic; every session already in sessions.txt must survive), never a whole-file overwrite:
#                          safe next to a live session (2026-11-15)
#   backstop SESSION       (standard since run 2) start ~/sts2keep/backstop_SESSION.sh on the Tokyo VM: it runs
#                          `colab stop -s SESSION` at CREATED + BUDGET_UNITS / UNITS_PER_HOUR h - BACKSTOP_MARGIN_S (120)
#                          whatever the chain, the keepalive or the Mac do, removes the keepalive row, and exits
#                          (the running check is anchored on '^bash /...': an unanchored pattern matched this very ssh
#                          command line, which contains the script name, and skipped the start - seen live 2026-11-15)
#   stage SESSION BUNDLE   one scp of BUNDLE (sts2fool-<sha>.tar.gz; a -noaot bundle is refused) + the bucket key;
#                          unpack under /content/sts2; copy start_line.sh and fool_go.sh to /content/sts2; fetch the
#                          k20 student from the bucket (STUDENT_BLOB) and check its sha256; write /content/sts2/line.env
#                          (CREATED from the state file, BUDGET_UNITS, UNITS_PER_HOUR, the plan knobs)
#   start SESSION          start fool_go.sh through start_line.sh (log /content/sts2/runs/<RUN_NAME>.chain.log)
#   status SESSION         one ssh: the chain log tail and fool_status.py --print
#
# --dry-run (first argument): print every remote / cloud command instead of running it; no colab, ssh, scp or gcloud
# call, nothing written outside a temporary directory (the line.env that stage would write is printed).
# Remote-call rules (kept from kick_provision.sh): every ssh / scp / gcloud call runs under a perl alarm; no sleep inside
# an ssh; daemons start with setsid nohup ... < /dev/null; no `pkill -f` pattern that could match the ssh's own command
# line; NEVER an ssh / scp to SESSION before `colab sessions` lists it (an ssh to a missing name makes the proxy create
# a billing CPU ghost session).
# Env: RUN_NAME (fool-a0-01), BUDGET_UNITS (60), UNITS_PER_HOUR (6.7), COLAB (~/.local/bin/colab), FOOL_OPS_DIR
# (~/.config/sts2train/fool: state + ssh config), KEY (~/.config/sts2train/gcs-sts2-ckpt.json: never printed, only
# copied to the VM), BUCKET, STUDENT_BLOB (runs/k20-kick/checkpoints/ckpt-0004440.pt), STUDENT_SHA256, STUDENT_NAME
# (student-k20-u4440.pt: the file name under /content/sts2/start), START_UPDATE (4440), and the plan knobs written to
# line.env: LR_PLAN WARM_U WARM_LR EVAL_EVERY EVAL_AT_EVERY EXTRA STOP_MARGIN_S FINAL_S, plus (written only when set;
# run 2) ASCENSION START_MODE EVAL_SET EVAL_AT_SET REF_A0 REF_A10 REF_EVAL REF_EVAL_AT (stage-0 references of the periodic /
# watch set by role, over REF_<TAG>; stage refuses a bundle that does not read them) SMOKE_PLAN SMOKE_EVERY SMOKE_AT_EVERY AB_SET
# REG_MIN_DROP REG_MIN_DROP_A0 REG_MIN_DROP_A10 DROP S_PER_UPDATE_REF START_DESC MIN_UPDATES AB_EV_S BASE_TOL (stage-0
# baseline tolerance of fool_smoke_check.py; 0.03 when unset) INPUTS_V3 (1 = the start reads inputs v3: fool_chain.sh adds
# --inputs-v3 to every trainer session, the stage-0 checks assert it; stage refuses a bundle that does not know the
# knob, and INPUTS_V3=1 without START_MODE=checkpoint) EFFECT_COLS (the start's effect-layout column count, asserted by
# fool_cuda_check.py; 541 = version-7 tables).
set -u
DRY=0; [ "${1:-}" = --dry-run ] && { DRY=1; shift; }
CMD=${1:-}; S=${2:-}
[ -n "$CMD" ] && [ -n "$S" ] || { sed -n '2,40p' "$0"; exit 2; }
shift 2
RUN_NAME=${RUN_NAME:-fool-a0-01}
COLAB=${COLAB:-$HOME/.local/bin/colab}
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPS=${FOOL_OPS_DIR:-$HOME/.config/sts2train/fool}
[ $DRY = 1 ] && OPS=$(mktemp -d "${TMPDIR:-/tmp}/fool-prov-dry.XXXXXX")
mkdir -p "$OPS"
STATE=$OPS/$S.state; CFG=$OPS/ssh_config
KEY=${KEY:-$HOME/.config/sts2train/gcs-sts2-ckpt.json}
BUCKET=${BUCKET:-gomoku-zero-20260816-ai-sts2train}
STUDENT_BLOB=${STUDENT_BLOB:-runs/k20-kick/checkpoints/ckpt-0004440.pt}
STUDENT_SHA256=${STUDENT_SHA256:-834b2a3efee69c1ee5aa273225ff04578946ff374e80e1a4def2e817512ffc5b}
VM=/content/sts2; H=colab-$S; RUN=$VM/runs/$RUN_NAME; LOG=$VM/runs/$RUN_NAME.chain.log
STUDENT=$VM/start/${STUDENT_NAME:-student-k20-u4440.pt}
TVM=instance-tokyo-0701-predict-raven; TPROJ=(--project project-a1c77ca6-822b-4f49-916 --zone asia-northeast1-b)

say() { echo "$(date '+%F %T') fool-provision[$CMD $S]$([ $DRY = 1 ] && echo ' DRY-RUN'): $*"; }
die() { say "$*"; exit 1; }
A() {   # TIMEOUT CMD...: one remote / cloud call under a perl alarm; printed instead in --dry-run
  if [ $DRY = 1 ]; then shift; printf '   would run:'; printf ' %q' "$@"; echo; return 0; fi
  perl -e 'alarm shift; exec @ARGV' "$@"
}
line_of() {
  if [ $DRY = 1 ]; then A 120 "$COLAB" --auth=adc sessions; echo "[$S] (dry-run: assumed listed, Hardware: A100)"; return 0; fi
  A 120 "$COLAB" --auth=adc sessions 2>/dev/null | grep "^\[$S\]"
}
guard() {
  local l; l=$(line_of) || die "$S is not listed by 'colab sessions': no ssh/scp (it would create a ghost CPU session)"
  [ $DRY = 1 ] && { echo "$l"; return 0; }
  echo "$l" | grep -q "Hardware: CPU" && die "$S is listed as a CPU session ($l): refusing"
  [ -f "$CFG" ] && grep -q "^Host $H\$" "$CFG" || die "no 'Host $H' in $CFG (run: $0 new $S)"
}
R() { A "$1" ssh -F "$CFG" "$H" "$2" < /dev/null; }
created() { [ -f "$STATE" ] && sed -n 's/^CREATED=//p' "$STATE" | tail -1; }
tokyo_check() {
  [ "${NO_KEEPALIVE_CHECK:-0}" = 1 ] && { say "NO_KEEPALIVE_CHECK=1: not checking the Tokyo keepalive"; return 0; }
  local o
  o=$(A 180 gcloud compute ssh "$TVM" "${TPROJ[@]}" --command "grep '^$S ' ~/sts2keep/sessions.txt && test -f ~/sts2keep/RUN && pgrep -f '[c]olab_keepalive' > /dev/null && echo KEEPALIVE-OK" < /dev/null 2>/dev/null)
  [ $DRY = 1 ] && { echo "$o"; return 0; }
  echo "$o" | grep -q KEEPALIVE-OK || die "the Tokyo keepalive does not ping $S: run '$0 keepalive $S' first"
  say "Tokyo keepalive pings $S"
}

case "$CMD" in
new)
  if [ $DRY = 0 ] && l=$(line_of); then die "$S already exists ($l): refusing"; fi
  # at most MAX_SESSIONS (2) Colab machines at once (the user's standing rule): count what `colab sessions` lists now
  if [ $DRY = 0 ]; then
    ls_out=$(A 120 "$COLAB" --auth=adc sessions 2>/dev/null) || die "'colab sessions' failed: not creating $S (the session count is unknown)"
    # session rows look like "[NAME] ... | Hardware: A100 | ..."; the CLI's own notices ("[colab] A new version ...",
    # "[colab] No active sessions found on server.") start with "[" too and must not be counted (2026-11-16: with no
    # session at all the first version of this check counted 4 notice lines and refused)
    nl=$(printf '%s\n' "$ls_out" | grep '^\[' | grep -vc '^\[colab\]' || true)
    [ "$nl" -lt "${MAX_SESSIONS:-2}" ] || die "colab sessions lists $nl session(s) (limit ${MAX_SESSIONS:-2}): not creating $S"
    say "colab sessions lists $nl session(s) (limit ${MAX_SESSIONS:-2})"
  else
    A 120 "$COLAB" --auth=adc sessions; echo "   (dry-run: a real 'new' refuses when this lists ${MAX_SESSIONS:-2} or more sessions)"
  fi
  t=$(date +%s)
  if [ $DRY = 1 ]; then A 600 "$COLAB" --auth=adc new --gpu A100 -s "$S"
  else
    ok=0
    for try in $(seq 1 30); do
      t=$(date +%s); say "colab new --gpu A100 -s $S (try $try/30)"
      A 600 "$COLAB" --auth=adc new --gpu A100 -s "$S" 2>&1 | grep -v "gcloud auth\|--scopes" | tail -3
      if l=$(line_of); then
        echo "$l"; echo "$l" | grep -q "Hardware: CPU" && die "$S came up as a CPU session: stop it by hand"
        ok=1; break
      fi
      say "not listed yet: retrying in 60 s"; sleep 60
    done
    [ $ok = 1 ] || die "no A100 after 30 tries"
  fi
  { echo "SESSION=$S"; echo "CREATED=$t"; echo "RUN_NAME=$RUN_NAME"; } > "$STATE"
  say "creation time $t -> $STATE (budget clock starts here)"
  grep -q "^Host $H\$" "$CFG" 2>/dev/null || cat >> "$CFG" <<EOF
Host $H
  User root
  ProxyCommand $COLAB --auth=adc ssh --proxy-mode -s $S
  StrictHostKeyChecking no
  UserKnownHostsFile /dev/null
  LogLevel ERROR
  ServerAliveInterval 30
  ConnectTimeout 60
EOF
  ;;
keepalive)
  line_of > /dev/null || die "$S is not listed: not registering it"
  # the Mac's sessions.json goes NEXT to the VM's (…incoming-SESSION) and only SESSION's entry is merged in
  # (fool_sessions_merge.py): an overwrite would replace / drop the entry of a session the VM already pings
  INC="~/.config/colab-cli/sessions.json.incoming-$S"
  A 180 gcloud compute scp "$HOME/.config/colab-cli/sessions.json" "$TVM:$INC" "${TPROJ[@]}" < /dev/null \
    || die "scp of sessions.json to $TVM failed: not registering $S"
  MB64=$(base64 < "$HERE/fool_sessions_merge.py" | tr -d '\n')
  A 180 gcloud compute ssh "$TVM" "${TPROJ[@]}" --command "echo $MB64 | base64 -d > ~/sts2keep/sessions_merge_$S.py && K= && while read -r n x; do [ -n \"\$n\" ] && K=\"\$K --keep \$n\"; done < ~/sts2keep/sessions.txt; python3 ~/sts2keep/sessions_merge_$S.py ~/.config/colab-cli/sessions.json $INC $S \$K && echo MERGE-OK" < /dev/null \
    | { while IFS= read -r line; do printf '%s\n' "$line" >&2; printf '%s\n' "$line"; done; } | grep -q MERGE-OK || [ $DRY = 1 ] || die "merging $S into the VM's sessions.json failed: not registering $S (the VM's file is unchanged)"
  A 180 gcloud compute ssh "$TVM" "${TPROJ[@]}" --command "if grep -q '^$S ' ~/sts2keep/sessions.txt; then echo present; else echo '$S $LOG' >> ~/sts2keep/sessions.txt; echo added; fi; test -f ~/sts2keep/RUN && echo RUN-flag || echo 'WARNING: keepalive loop not running'; pgrep -af '[c]olab_keepalive' || echo 'WARNING: no colab_keepalive process'" < /dev/null
  ;;
backstop)
  C=$(created); [ -n "$C" ] || { [ $DRY = 1 ] && C=$(date +%s); }; [ -n "$C" ] || die "no CREATED in $STATE (run new first)"
  BT_AT=$(python3 -I -c 'import sys; c, u, h, m = int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]); print(c + int(u / h * 3600) - m)' \
            "$C" "${BUDGET_UNITS:-60}" "${UNITS_PER_HOUR:-6.7}" "${BACKSTOP_MARGIN_S:-120}")
  say "backstop: colab stop -s $S at epoch $BT_AT ($(date -u -r "$BT_AT" '+%F %T' 2>/dev/null || date -u -d "@$BT_AT" '+%F %T') UTC)"
  BS=$(sed -e "s/@S@/$S/g" -e "s/@RUN@/$RUN_NAME/g" -e "s/@T@/$BT_AT/g" -e "s/@C@/$C/g" \
           -e "s|@WHAT@|${BUDGET_UNITS:-60} units at ${UNITS_PER_HOUR:-6.7}/h minus ${BACKSTOP_MARGIN_S:-120} s|" <<'BSEOF'
#!/bin/bash
# independent hard stop of Colab session @S@ (@RUN@): @WHAT@, from creation @C@
export PATH=$HOME/.local/bin:$PATH
T=@T@
while [ "$(date +%s)" -lt $T ]; do sleep 60; done
echo "$(date -u +%FT%TZ) backstop: stopping @S@" >> ~/sts2keep/keepalive.log
timeout -k 5 120 colab --auth=adc stop -s @S@ >> ~/sts2keep/keepalive.log 2>&1
grep -v "^@S@ " ~/sts2keep/sessions.txt > ~/sts2keep/sessions.bs-@S@.tmp; mv ~/sts2keep/sessions.bs-@S@.tmp ~/sts2keep/sessions.txt
echo "$(date -u +%FT%TZ) backstop: done" >> ~/sts2keep/keepalive.log
BSEOF
)
  if [ $DRY = 1 ]; then echo "   the script that would be written to ~/sts2keep/backstop_$S.sh on $TVM:"; echo "$BS" | sed 's/^/     | /'; fi
  B64=$(printf '%s\n' "$BS" | base64 | tr -d '\n')
  A 180 gcloud compute ssh "$TVM" "${TPROJ[@]}" --command "pgrep -f '^bash /[^ ]*/backstop_$S[.]sh' > /dev/null && { echo 'backstop already running'; exit 0; }; echo $B64 | base64 -d > ~/sts2keep/backstop_$S.sh && chmod +x ~/sts2keep/backstop_$S.sh && cd ~/sts2keep && (setsid nohup bash ~/sts2keep/backstop_$S.sh > /dev/null 2>&1 < /dev/null &); sleep 2; pgrep -af '^bash /[^ ]*/backstop_$S[.]sh' || echo 'WARNING: backstop not running'" < /dev/null
  ;;
stage)
  BT=${1:-}; [ -f "$BT" ] || die "usage: $0 stage $S BUNDLE.tar.gz (no file '$BT')"
  BN=$(basename "$BT"); BD=${BN%.tar.gz}
  case "$BD" in *-noaot) die "$BN has no linux-x64 library (an inspection-only build): build the .so first" ;; esac
  if [ -n "${ASCENSION_MIX:-}" ] && ! tar -xOzf "$BT" "$BD/fool/fool_chain.sh" 2>/dev/null | grep -q ASCENSION_MIX; then
    die "ASCENSION_MIX is set but $BN's fool_chain.sh does not read it (the knob would be ignored silently)"
  fi
  if [ -n "${BASE_TOL:-}" ] && ! tar -xOzf "$BT" "$BD/fool/fool_smoke_check.py" 2>/dev/null | grep -q BASE_TOL; then
    die "BASE_TOL is set but $BN's fool_smoke_check.py does not read it (the knob would be ignored silently)"
  fi
  if [ -n "${INPUTS_V3:-}" ] && [ "${INPUTS_V3}" != 0 ]; then
    [ "$INPUTS_V3" = 1 ] || die "INPUTS_V3 '$INPUTS_V3' is not 0 / 1"
    [ "${START_MODE:-}" = checkpoint ] || die "INPUTS_V3=1 needs START_MODE=checkpoint (a start made by sts2train transplant-v3)"
    tar -xOzf "$BT" "$BD/fool/fool_chain.sh" 2>/dev/null | grep -q INPUTS_V3 \
      && tar -xOzf "$BT" "$BD/fool/fool_cuda_check.py" 2>/dev/null | grep -q -- --inputs-v3 \
      && tar -xOzf "$BT" "$BD/fool/fool_smoke_check.py" 2>/dev/null | grep -q INPUTS_V3 \
      || die "INPUTS_V3=1 but $BN's fool_chain.sh / fool_cuda_check.py / fool_smoke_check.py do not read it (the run would not be checked as an inputs-v3 run)"
  fi
  if [ -n "${INPUTS_V4:-}" ] && [ "${INPUTS_V4}" != 0 ]; then
    [ "$INPUTS_V4" = 1 ] || die "INPUTS_V4 '$INPUTS_V4' is not 0 / 1"
    [ "${START_MODE:-}" = checkpoint ] || die "INPUTS_V4=1 needs START_MODE=checkpoint (a start made by sts2train transplant-v4)"
    tar -xOzf "$BT" "$BD/fool/fool_chain.sh" 2>/dev/null | grep -q INPUTS_V4 \
      && tar -xOzf "$BT" "$BD/fool/fool_cuda_check.py" 2>/dev/null | grep -q -- --inputs-v4 \
      && tar -xOzf "$BT" "$BD/fool/fool_smoke_check.py" 2>/dev/null | grep -q INPUTS_V4 \
      || die "INPUTS_V4=1 but $BN's fool_chain.sh / fool_cuda_check.py / fool_smoke_check.py do not read it (the run would not be checked as an inputs-v4 run)"
  fi
  if [ -n "${REF_EVAL:-}${REF_EVAL_AT:-}" ] && ! { tar -xOzf "$BT" "$BD/fool/fool_common.py" 2>/dev/null | grep -q REF_EVAL_AT \
      && tar -xOzf "$BT" "$BD/fool/fool_chain.sh" 2>/dev/null | grep -q REF_EVAL_AT; }; then
    die "REF_EVAL / REF_EVAL_AT are set but $BN's fool_common.py / fool_chain.sh do not read them (stage 0 would compare with the wrong reference)"
  fi
  if [ -n "${EFFECT_COLS:-}" ] && ! tar -xOzf "$BT" "$BD/fool/fool_chain.sh" 2>/dev/null | grep -q EFFECT_COLS; then
    die "EFFECT_COLS is set but $BN's fool_chain.sh does not read it (the knob would be ignored silently)"
  fi
  case "${EI:-0}" in 0|1) ;; *) die "EI must be 0 or 1" ;; esac
  EI_VALUES=("EI=${EI:-0}")
  [ -z "${EI_STATES:-}" ] || EI_VALUES+=("EI_STATES=${EI_STATES}")
  [ -z "${EI_SHARE:-}" ] || EI_VALUES+=("EI_SHARE=${EI_SHARE}")
  [ -z "${EI_MAX_STATES:-}" ] || EI_VALUES+=("EI_MAX_STATES=${EI_MAX_STATES}")
  [ -z "${EI_BATCH_STATES:-}" ] || EI_VALUES+=("EI_BATCH_STATES=${EI_BATCH_STATES}")
  [ -z "${EI_K:-}" ] || EI_VALUES+=("EI_K=${EI_K}")
  [ -z "${EI_R:-}" ] || EI_VALUES+=("EI_R=${EI_R}")
  [ -z "${EI_ROOMS:-}" ] || EI_VALUES+=("EI_ROOMS=${EI_ROOMS}")
  [ -z "${EI_TEMPERATURE:-}" ] || EI_VALUES+=("EI_TEMPERATURE=${EI_TEMPERATURE}")
  [ -z "${EI_TILT:-}" ] || EI_VALUES+=("EI_TILT=${EI_TILT}")
  [ -z "${EI_COEF:-}" ] || EI_VALUES+=("EI_COEF=${EI_COEF}")
  [ -z "${EI_RAMP:-}" ] || EI_VALUES+=("EI_RAMP=${EI_RAMP}")
  [ -z "${EI_REPLAY_SIZE:-}" ] || EI_VALUES+=("EI_REPLAY_SIZE=${EI_REPLAY_SIZE}")
  [ -z "${EI_BATCH_SIZE:-}" ] || EI_VALUES+=("EI_BATCH_SIZE=${EI_BATCH_SIZE}")
  [ -z "${EI_TTL:-}" ] || EI_VALUES+=("EI_TTL=${EI_TTL}")
  [ -z "${EI_USES:-}" ] || EI_VALUES+=("EI_USES=${EI_USES}")
  [ -z "${EI_AUDIT_FRACTION:-}" ] || EI_VALUES+=("EI_AUDIT_FRACTION=${EI_AUDIT_FRACTION}")
  [ -z "${EI_SEED:-}" ] || EI_VALUES+=("EI_SEED=${EI_SEED}")
  [ -z "${EI_MIX:-}" ] || EI_VALUES+=("EI_MIX=${EI_MIX}")
  [ -z "${EI_SHRINK:-}" ] || EI_VALUES+=("EI_SHRINK=${EI_SHRINK}")
  [ -z "${EI_GRAD_CAP:-}" ] || EI_VALUES+=("EI_GRAD_CAP=${EI_GRAD_CAP}")
  [ -z "${EI_GAIN_AUDIT:-}" ] || EI_VALUES+=("EI_GAIN_AUDIT=${EI_GAIN_AUDIT}")
  [ -z "${EI_GATE_MIN:-}" ] || EI_VALUES+=("EI_GATE_MIN=${EI_GATE_MIN}")
  python3 -I "$HERE/fool_ei.py" json "${EI_VALUES[@]}" >/dev/null || die "invalid EI settings"
  if [ "${EI:-0}" = 1 ]; then
    python3 -I "$HERE/fool_ei.py" bundle "$BT" "$BD" || die "EI requires a fresh bundle with training search, replay, masked-step binding and GPU checks"
  fi
  case "${SEARCH_FINAL:-}" in ""|S1) ;; *) die "SEARCH_FINAL needs S1 or empty" ;; esac
  if [ -n "${SEARCH_FINAL:-}${SEARCH_FINAL_GAMES:-}${SEARCH_FINAL_S:-}" ]; then
    python3 -I - "$BT" "$BD" <<'PY' || die "SEARCH_FINAL knobs require a new bundle with the search runner, GPU check and S1 trainer wheel"
import io, sys, tarfile, zipfile
with tarfile.open(sys.argv[1]) as t:
    root = sys.argv[2]
    chain = t.extractfile(root + '/fool/fool_chain.sh').read()
    assert all(k in chain for k in (b'SEARCH_FINAL', b'SEARCH_FINAL_GAMES', b'SEARCH_FINAL_S'))
    assert t.getmember(root + '/fool/fool_search_final.py')
    wheels = [m for m in t.getmembers() if '/wheels/sts2train_smoke-' in m.name and m.name.endswith('.whl')]
    assert len(wheels) == 1
    with zipfile.ZipFile(io.BytesIO(t.extractfile(wheels[0]).read())) as z:
        assert b'S1' in z.read('sts2train/eval_settings.py')
        assert b'--fight-search-preset' in z.read('sts2train/fsearch_eval.py')
        assert z.getinfo('sts2train/fsearch_check.py')
PY
  fi
  if [ -n "${SEARCH_FINAL:-}" ]; then
    [ -n "${AB_SET:-}" ] || die "SEARCH_FINAL needs AB_SET (the final-only test set)"
  fi
  for k in SEARCH_FINAL_GAMES SEARCH_FINAL_S; do
    eval "v=\${$k:-}"
    [ -n "$v" ] || continue
    case "$v" in *[!0-9]*) die "$k must be a positive integer" ;; esac
    [ "$v" -gt 0 ] || die "$k must be positive"
  done
  [ $DRY = 1 ] || [ -f "$KEY" ] || die "bucket key $KEY missing"
  C=$(created); [ -n "$C" ] || { [ $DRY = 1 ] && C=$(date +%s); } ; [ -n "$C" ] || die "no CREATED in $STATE (run new first)"
  guard; tokyo_check
  T=$(mktemp -d "${TMPDIR:-/tmp}/fool-stage.XXXXXX"); trap 'rm -rf "$T"' EXIT
  cat > "$T/line.env" <<EOF
# line.env of $RUN_NAME on $S, written by fool_provision.sh stage at $(date -u '+%F %T') UTC
BUNDLE=$VM/$BD
FOOL_DIR=$VM/$BD/fool
RUN=$RUN
STUDENT=$STUDENT
CREATED=$C
BUDGET_UNITS=${BUDGET_UNITS:-60}
UNITS_PER_HOUR=${UNITS_PER_HOUR:-6.7}
STOP_MARGIN_S=${STOP_MARGIN_S:-900}
FINAL_S=${FINAL_S:-1800}
TAG=${TAG:-fool}
BUCKET=$BUCKET
START_UPDATE=${START_UPDATE:-4440}
WARM_U=${WARM_U:-30}
WARM_LR=${WARM_LR:-1e-5}
LR_PLAN="${LR_PLAN:-5e-5:0.55 2.5e-5:0.25 1.25e-5:0.20}"
EVAL_EVERY=${EVAL_EVERY:-100}
EVAL_AT_EVERY=${EVAL_AT_EVERY:-300}
EXTRA="${EXTRA:-}"
EOF
  for k in ASCENSION START_MODE EVAL_SET EVAL_AT_SET REF_A0 REF_A10 REF_EVAL REF_EVAL_AT SMOKE_PLAN SMOKE_EVERY SMOKE_AT_EVERY AB_SET \
           REG_MIN_DROP REG_MIN_DROP_A0 REG_MIN_DROP_A10 DROP S_PER_UPDATE_REF START_DESC MIN_UPDATES AB_EV_S \
           ASCENSION_MIX BASE_TOL INPUTS_V3 INPUTS_V4 EFFECT_COLS EI EI_STATES EI_SHARE EI_MAX_STATES EI_BATCH_STATES EI_K EI_R EI_ROOMS EI_TEMPERATURE EI_TILT EI_COEF EI_RAMP EI_REPLAY_SIZE EI_BATCH_SIZE EI_TTL EI_USES EI_AUDIT_FRACTION EI_SEED EI_MIX EI_SHRINK EI_GRAD_CAP EI_GAIN_AUDIT EI_GATE_MIN SEARCH_FINAL SEARCH_FINAL_GAMES SEARCH_FINAL_S; do
    eval "v=\${$k:-}"; [ -n "$v" ] && printf '%s="%s"\n' "$k" "$v" >> "$T/line.env"
  done
  say "line.env:"; sed 's/^/    /' "$T/line.env"
  R 120 "if pgrep -f 'bash fool_go[.]sh' > /dev/null || pgrep -f 'fool/fool_chain[.]sh' > /dev/null; then echo CHAIN-RUNNING; exit 3; fi; mkdir -p $VM/runs $VM/start" \
    || die "the chain is running on $S (or the ssh failed)"
  A 900 scp -q -F "$CFG" "$BT" "$T/line.env" "$KEY" "$H:$VM/" < /dev/null || die "scp failed"
  R 900 "cd $VM && chmod 600 $(basename "$KEY") && tar xzf $BN && test -x $BD/run_train.sh && test -s $BD/lib/Sts2Sim.Vec.so && cp $BD/fool/start_line.sh $BD/fool/fool_go.sh $VM/ \
    && ( [ -s $STUDENT ] || python3 $BD/fool/w3m_fetch.py --key $(basename "$KEY") --bucket $BUCKET --blob $STUDENT_BLOB --dest $STUDENT --wait 600 ) \
    && test \"\$(sha256sum $STUDENT | cut -d' ' -f1)\" = $STUDENT_SHA256 && echo student sha256 ok \
    && nproc && nvidia-smi --query-gpu=name,memory.total --format=csv,noheader && df -h /content | tail -1" \
    || die "remote unpack / student fetch / sha256 check failed"
  say "staged"
  ;;
start)
  guard; tokyo_check
  R 120 "cd $VM && test -f line.env && test -f fool_go.sh || { echo not staged; exit 3; }; bash $VM/start_line.sh fool_go.sh $LOG" || die "start failed"
  [ $DRY = 1 ] || sleep 20
  guard
  R 60 "head -n 5 $LOG; echo ...; tail -n 2 $LOG; pgrep -af 'bash fool_go[.]sh'"
  ;;
status)
  guard
  R 90 "tail -n 12 $LOG 2>/dev/null || echo 'no chain log'; F=\$(sed -n 's/^FOOL_DIR=//p' $VM/line.env); python3 -I \$F/fool_status.py $RUN --line-env $VM/line.env --print --dry-run; nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader"
  C=$(created); [ -n "$C" ] && say "runtime age $(( ($(date +%s) - C) / 60 )) min"
  ;;
*) sed -n '2,40p' "$0"; exit 2 ;;
esac
[ $DRY = 1 ] && rm -rf "$OPS"
exit 0

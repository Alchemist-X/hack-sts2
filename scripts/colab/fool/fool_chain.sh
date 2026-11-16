#!/bin/bash
# fool_chain.sh LINE_ENV [--dry-run]   (runs ON the Colab VM; docs/fool-run-plan-2026-11-14.md)
#
# The unattended chain of ONE Colab A100 runtime for the first Fool training run (game v0.113.0, character FOOL,
# Ascension 0, no teacher, start = the Silent student u4440 converted with transplant-inputs / -effects / -fool, all
# three input sets, the full training monitor with in-process alerts). Stages:
#   0  prepare + GPU smoke (must pass before anything else spends time):
#        P  convert the student (three transplants, CPU) into RUN/checkpoints/ckpt-<START>.pt; fool_cuda_check.py
#           (load on CUDA, effect residual cache on CUDA); evaluate the start on fool-a0-dev-s128 and
#           fool-a10-dev-s128 into RUN/evals/baseline/{a0,a10} (the paired baseline of every later comparison)
#        S  RUN-smoke: two short trainer sessions from the start (START -> START+6, then a resume to START+9) with
#           compile + bf16, every input set, --diag-all, in-training evals (fool-a0 every 3, fool-a10 eval-at every 6),
#           a probe alert pushed to the bucket by the trainer itself; fool_smoke_check.py writes RUN/STAGE0_PASS or
#           RUN/STAGE0_FAIL. A failure ends the chain (": done" -> the keepalive stops the runtime).
#   1  training: W warm-up (WARM_U updates at WARM_LR: fresh Adam moments for the zero-initialised Fool outlets), then
#      one phase per LR_PLAN entry LR:FRACTION, each a share of the time between the main start and the training
#      deadline. The stop rules run every WD_POLL seconds inside the session loop (fool_guard.py): hard_stop / deadline,
#      non-finite loss (first: next phase from the last checkpoint; second: stop), regression against the start on
#      either Fool set (stop), throughput collapse (first: restart the session; second: stop), drop from the best
#      inside a phase (next, lower phase). A stall watchdog (metrics.jsonl not growing for WD_STALL_S) counts as a
#      failure; 3 failures in a row stop training. Every STATUS_EVERY_S the chain writes fool-status.{json,txt} and
#      uploads it with alerts / guard / phase files (the trainer's own --alert-cmd uploads each alert at once).
#   2  final: the newest checkpoint (no selection) is evaluated on both Fool sets (same seeds, device and bundle as the
#      baseline), plus best.pt on fool-a0 when it differs and time allows (marked as selected); `sts2train compare`
#      baseline vs final; fool_report.py writes RUN/final/summary.{md,json} in Chinese; one gcs_sync pass, the final
#      files, and the empty object final/DONE go to the bucket; the last line is "fool-<TAG>: done".
# Money: every deadline comes from line.env's CREATED (runtime creation epoch), BUDGET_UNITS and UNITS_PER_HOUR:
#   hard end = CREATED + BUDGET_UNITS / UNITS_PER_HOUR h - STOP_MARGIN_S; training deadline = hard end - FINAL_S.
#   Nothing starts after the hard end; every evaluation / upload timeout is capped by it; fool_go.sh's dead-man ends the
#   chain with ": done" at the hard end + DEADMAN_GRACE_S whatever it is doing.
# Re-running the chain continues: the start and the baselines are kept, stage 0 is skipped once RUN/STAGE0_PASS
# exists, finished phases are listed in RUN/phases_done.txt, RUN/TRAINING_OVER skips stage 1, finished evaluations
# (report.json) are kept.
# Run 2 (docs/fool-run2-plan-2026-11-15.md) uses the same chain through line.env parameters only: START_MODE=checkpoint
# (STUDENT is already a full Fool checkpoint: copied, not converted), ASCENSION=10, EVAL_SET=fool-a10-dev-s128 /
# EVAL_AT_SET=fool-a0-dev-s128 (the primary curve and the regression watch swap), REF_A0 / REF_A10 (stage 0 reproduces
# run 1's evaluations of the start), SMOKE_PLAN="1" with SMOKE_EVERY=1 / SMOKE_AT_EVERY=1 (stage 0 = one update with
# one in-training evaluation on each set), AB_SET=fool-a10-ab-s512 (stage 2 only: the newest checkpoint AND the start on
# 512 frozen seeds, paired; first in the final stage so the headline fits), REG_MIN_DROP_A0 (a wider regression margin
# on the watch set).
# Runs fool-a10-10 / -11 (2026-11-16, same chain): EVAL_SET=fool-a10-ab-s512 (512 games, every 100: the periodic set
# that drives best.pt and the drop rule), EVAL_AT_SET=fool-a10-dev-s128 (128 games, every 300: the watch set, kept for
# comparison with earlier curves), AB_SET=fool-a10-ab2-s512 (new, final only). Both in-training sets are A10 sets, so
# the directory tag is fool_common.set_tag (a10ab / a10, no longer "a10" for any "-a10-" name) and the stage-0
# references are given by role: REF_EVAL (periodic) / REF_EVAL_AT (watch). The chain refuses two sets with one tag and
# an AB_SET that is also an in-training set.
# Log: "YYYY-MM-DD HH:MM:SS fool-<TAG>: ..." on stdout (redirected by start_line.sh to <RUN>.chain.log). Every terminal
# path ends with a line ending in ": done" and no earlier line does (the Tokyo keepalive stops the runtime on it).
#
# LINE_ENV (KEY=VALUE, sourced, copied to RUN/line.env): BUNDLE RUN STUDENT CREATED (required); BUDGET_UNITS (60)
# UNITS_PER_HOUR (6.7) STOP_MARGIN_S (900) FINAL_S (1800) TAG (fool) BUCKET STS (/content/sts2) START_UPDATE (4440)
# WARM_U (30) WARM_LR (1e-5) LR_PLAN ("5e-5:0.55 2.5e-5:0.25 1.25e-5:0.20") EVAL_EVERY (100) EVAL_AT_EVERY (300)
# ENVS (2048) ROLLOUT (64) MINIBATCH (4096) THREADS (12) EXTRA ("") REG_GRACE_U (150) DROP (0.03) COLLAPSE_FRAC (0.4)
# BASE_TOL (0.03) MIN_UPDATES (300) ASCENSION (0) START_MODE (transplant|checkpoint) EVAL_SET (fool-a0-dev-s128)
# EVAL_AT_SET (fool-a10-dev-s128) REF_A0 REF_A10 (REF_<TAG>) REF_EVAL / REF_EVAL_AT (the periodic / watch set's stage-0
# reference by role; win over REF_<TAG>; needed when both sets are A10 sets) SMOKE_PLAN ("6 3") SMOKE_EVERY (3) SMOKE_AT_EVERY (6) AB_SET ("")
# INPUTS_V3 (0; 1 = the start checkpoint reads inputs v3: every trainer session (smoke and main) gets --inputs-v3 in its
# fixed flag list, fool_cuda_check.py asserts the arch flag / outlets / library buffers, fool_smoke_check.py the smoke
# run's arch and the three outlets in the monitor; needs START_MODE checkpoint, the start made by `sts2train
# transplant-v3`) EFFECT_COLS ("": when set, fool_cuda_check.py asserts the start's effect layout has that many columns,
# 541 = version-7 tables);
# SEARCH_FINAL (empty = off, S1 = official network + fight search), SEARCH_FINAL_GAMES (128, first games of AB_SET),
# SEARCH_FINAL_S (900, time cap within the remaining budget). Search runs last after normal results are saved.
# stand-ins for tests: TRAIN EV CUDA_CHECK UPLOAD SYNC=0 EXPECT_DEVICE
# EXPECT_COMPILE ALERT_DRY=1 DEVICE COMPILE_MODE; timing knobs WD_POLL (60) WD_STALL_S (2700) WD_FIRST_S (3600)
# WD_GRACE (60) STATUS_EVERY_S (300) START_MARGIN_S (300) MIN_H (0.05) RECONT_H (0.25) RETRY_SLEEPS ("60 300 900")
# SESSION_MAX (8) SMOKE_SESSION_S (2400) EV_S (900) PREP_EV_S (900) AUX_TO_S (300) UPLOAD_TO_S (600).
# --dry-run: print the resolved budget, the phase windows and the first session's trainer command, then exit 0
# (no trainer, no evaluator, no bucket, nothing written).
set -u
SPEC=${1:-}; DRY=0; [ "${2:-}" = --dry-run ] && DRY=1
TAG=fool; FINISHED=0
log() { local m="$*"; case "$m" in *": done") m="$m." ;; esac; echo "$(date -u '+%F %T') fool-$TAG: $m"; }
finish() {
  FINISHED=1
  if [ -n "${1:-}" ]; then echo "$(date -u '+%F %T') fool-$TAG: $1: done"; else echo "$(date -u '+%F %T') fool-$TAG: done"; fi
}
if [ -z "$SPEC" ] || [ ! -f "$SPEC" ]; then finish "usage: fool_chain.sh LINE_ENV [--dry-run] (no spec '$SPEC')"; exit 2; fi

# ------------------------------------------------------------------------------------------------ spec + defaults
BUDGET_UNITS=60; UNITS_PER_HOUR=6.7; STOP_MARGIN_S=900; FINAL_S=1800; STS=/content/sts2
BUCKET=gomoku-zero-20260816-ai-sts2train; SYNC=1; START_UPDATE=4440; WARM_U=30; WARM_LR=1e-5
LR_PLAN="5e-5:0.55 2.5e-5:0.25 1.25e-5:0.20"; EVAL_EVERY=100; EVAL_AT_EVERY=300; ENVS=2048; ROLLOUT=64
MINIBATCH=4096; THREADS=12; EXTRA=""; ASCENSION=0; START_MODE=transplant; EVAL_SET=fool-a0-dev-s128
EVAL_AT_SET=fool-a10-dev-s128; SMOKE_PLAN="6 3"; SMOKE_EVERY=3; SMOKE_AT_EVERY=6; AB_SET=""; DEVICE=cuda; COMPILE_MODE=default; EXPECT_DEVICE=""; EXPECT_COMPILE=""
ALERT_DRY=0
WD_POLL=60; WD_STALL_S=2700; WD_FIRST_S=3600; WD_GRACE=60; STATUS_EVERY_S=300; START_MARGIN_S=300; MIN_H=0.05
RECONT_H=0.25; RETRY_SLEEPS="60 300 900"; SESSION_MAX=8; SMOKE_SESSION_S=2400; EV_S=900; PREP_EV_S=900; AUX_TO_S=300
UPLOAD_TO_S=600; PROGRESS_U=100; AB_EV_S=1200; INPUTS_V3=0; INPUTS_V4=0; EFFECT_COLS=""
EI=0; EI_CHECK="python3 -m sts2train.ei_check"
EI_STATES="24"
EI_SHARE="0.3"
EI_MAX_STATES="1024"
EI_BATCH_STATES="32"
EI_K="6"
EI_R="8"
EI_ROOMS="elite+boss"
EI_TEMPERATURE="0.1"
EI_TILT="1.0"
EI_COEF="0.2"
EI_RAMP="50"
EI_REPLAY_SIZE="4096"
EI_BATCH_SIZE="16"
EI_TTL="32"
EI_USES="4"
EI_AUDIT_FRACTION="0.05"
EI_SEED="0"
EI_MIX="0.3"
EI_SHRINK="2.0"
EI_GRAD_CAP="0.25"
EI_GAIN_AUDIT="0.3"
EI_GATE_MIN="200"
SEARCH_FINAL=""; SEARCH_FINAL_GAMES=128; SEARCH_FINAL_S=900
SEARCH_CHECK="python3 -m sts2train.fsearch_check"; SEARCH_EVAL="python3 -m sts2train.fsearch_eval"
BUNDLE=""; RUN=""; STUDENT=""; CREATED=""; TRAIN=""; EV=""; CUDA_CHECK=""; UPLOAD=""
# shellcheck disable=SC1090
. "$SPEC"
TAG=${TAG:-fool}
missing=""
for k in BUNDLE RUN STUDENT CREATED; do eval "v=\${$k:-}"; [ -n "$v" ] || missing="$missing $k"; done
[ -z "$missing" ] || { finish "spec $SPEC lacks$missing"; exit 2; }
case "$CREATED" in *[!0-9]*|"") finish "CREATED '$CREATED' is not a UNIX time (integer)"; exit 2 ;; esac
[ "$CREATED" -gt 1000000000 ] || { finish "CREATED '$CREATED' is not a UNIX time"; exit 2; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN=${RUN%/}; SMOKE=$RUN-smoke
EV_DEFAULT="python3 -m sts2train.cli"
TRAIN=${TRAIN:-"bash $BUNDLE/run_train.sh"}; EV=${EV:-$EV_DEFAULT}
CUDA_CHECK=${CUDA_CHECK:-"python3 $HERE/fool_cuda_check.py"}
UPLOAD=${UPLOAD:-"python3 $HERE/kick_upload.py"}
KEY=$STS/gcs-sts2-ckpt.json
EXPECT_DEVICE=${EXPECT_DEVICE:-$DEVICE}; EXPECT_COMPILE=${EXPECT_COMPILE:-$COMPILE_MODE}
read -r MONEY_END HARD DL < <(python3 -I -c '
import sys
c, u, h, m, f = int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
me = c + int(u / h * 3600); print(me, me - m, me - m - f)' "$CREATED" "$BUDGET_UNITS" "$UNITS_PER_HOUR" "$STOP_MARGIN_S" "$FINAL_S")
START_CK=$RUN/checkpoints/ckpt-$(printf '%07d' "$START_UPDATE").pt
REF_CK=$STS/start/s-fool-u$START_UPDATE.pt
SMOKE_TARGETS=""; acc=$START_UPDATE
for k in $SMOKE_PLAN; do acc=$((acc + k)); SMOKE_TARGETS="$SMOKE_TARGETS $acc"; done
SMOKE_TARGETS=${SMOKE_TARGETS# }; SMOKE_END=$acc
case "$START_MODE" in transplant|checkpoint) ;; *) finish "START_MODE '$START_MODE' is not transplant / checkpoint"; exit 2 ;; esac
case "$INPUTS_V3" in 0|1) ;; *) finish "INPUTS_V3 '$INPUTS_V3' is not 0 / 1"; exit 2 ;; esac
if [ "$INPUTS_V3" = 1 ] && [ "$START_MODE" != checkpoint ]; then
  finish "INPUTS_V3=1 needs START_MODE checkpoint (a start made by sts2train transplant-v3); the transplant path does not add inputs v3"; exit 2
fi
case "$INPUTS_V4" in 0|1) ;; *) finish "INPUTS_V4 '$INPUTS_V4' is not 0 / 1"; exit 2 ;; esac
if [ "$INPUTS_V4" = 1 ] && [ "$START_MODE" != checkpoint ]; then
  finish "INPUTS_V4=1 needs START_MODE checkpoint (a start made by sts2train transplant-v4); the transplant path does not add inputs v4"; exit 2
fi
case "$EFFECT_COLS" in *[!0-9]*) finish "EFFECT_COLS '$EFFECT_COLS' is not a number"; exit 2 ;; esac
case "$SEARCH_FINAL" in ""|S1) ;; *) finish "SEARCH_FINAL '$SEARCH_FINAL' needs S1 or empty"; exit 2 ;; esac
for k in SEARCH_FINAL_GAMES SEARCH_FINAL_S; do
  eval "v=\${$k}"
  case "$v" in ""|*[!0-9]*) finish "$k must be a positive integer"; exit 2 ;; esac
  [ "$v" -gt 0 ] || { finish "$k must be positive"; exit 2; }
done
if [ -n "$SEARCH_FINAL" ] && [ -z "$AB_SET" ]; then
  finish "SEARCH_FINAL needs AB_SET (the final-only test set)"; exit 2
fi
case "$EI" in 0|1) ;; *) finish "EI must be 0 or 1"; exit 2 ;; esac
EI_VALUES=("EI=$EI")
EI_VALUES+=("EI_STATES=${EI_STATES}")
EI_VALUES+=("EI_SHARE=${EI_SHARE}")
EI_VALUES+=("EI_MAX_STATES=${EI_MAX_STATES}")
EI_VALUES+=("EI_BATCH_STATES=${EI_BATCH_STATES}")
EI_VALUES+=("EI_K=${EI_K}")
EI_VALUES+=("EI_R=${EI_R}")
EI_VALUES+=("EI_ROOMS=${EI_ROOMS}")
EI_VALUES+=("EI_TEMPERATURE=${EI_TEMPERATURE}")
EI_VALUES+=("EI_TILT=${EI_TILT}")
EI_VALUES+=("EI_COEF=${EI_COEF}")
EI_VALUES+=("EI_RAMP=${EI_RAMP}")
EI_VALUES+=("EI_REPLAY_SIZE=${EI_REPLAY_SIZE}")
EI_VALUES+=("EI_BATCH_SIZE=${EI_BATCH_SIZE}")
EI_VALUES+=("EI_TTL=${EI_TTL}")
EI_VALUES+=("EI_USES=${EI_USES}")
EI_VALUES+=("EI_AUDIT_FRACTION=${EI_AUDIT_FRACTION}")
EI_VALUES+=("EI_SEED=${EI_SEED}")
EI_VALUES+=("EI_MIX=${EI_MIX}")
EI_VALUES+=("EI_SHRINK=${EI_SHRINK}")
EI_VALUES+=("EI_GRAD_CAP=${EI_GRAD_CAP}")
EI_VALUES+=("EI_GAIN_AUDIT=${EI_GAIN_AUDIT}")
EI_VALUES+=("EI_GATE_MIN=${EI_GATE_MIN}")
EI_JSON=$(python3 -I "$HERE/fool_ei.py" json "${EI_VALUES[@]}") || { finish "invalid EI settings"; exit 2; }
EI_FLAGS=()
while IFS= read -r flag; do EI_FLAGS+=("$flag"); done < <(python3 -I "$HERE/fool_ei.py" flags "${EI_VALUES[@]}")
CUDA_FLAGS=""
[ "$INPUTS_V3" = 1 ] && CUDA_FLAGS="--inputs-v3"
[ "$INPUTS_V4" = 1 ] && CUDA_FLAGS="$CUDA_FLAGS --inputs-v4"
[ -n "$EFFECT_COLS" ] && CUDA_FLAGS="$CUDA_FLAGS --expect-effect-columns $EFFECT_COLS"
# the directory tag of a seed set = fool_common.set_tag (keep the two in step): the dev sets keep "a0" / "a10", any
# other name drops "fool-", the "-s<N>" suffix, a "-dev" and every "-" (fool-a10-ab-s512 -> a10ab)
tag_of() { case "$1" in
  fool-a0-dev-s128) echo a0 ;; fool-a10-dev-s128) echo a10 ;;
  *) local t=${1#fool-}; t=$(printf '%s' "$t" | sed -E 's/-s[0-9]+$//; s/-dev$//; s/[^A-Za-z0-9]//g' | tr 'A-Z' 'a-z')
     echo "${t:-set}" ;;
esac; }
PRIM=$EVAL_SET; WATCH=$EVAL_AT_SET; PT=$(tag_of "$PRIM"); WT=$(tag_of "$WATCH")
if [ "$PT" = "$WT" ]; then finish "EVAL_SET $PRIM and EVAL_AT_SET $WATCH share the directory tag '$PT'"; exit 2; fi
if [ -n "$AB_SET" ] && { [ "$AB_SET" = "$PRIM" ] || [ "$AB_SET" = "$WATCH" ]; }; then
  finish "AB_SET $AB_SET is also an in-training set: the final-only test must be a set training never evaluates"; exit 2
fi
REF_P=${REF_EVAL:-}; REF_W=${REF_EVAL_AT:-}     # stage-0 references by role (fool_common.ref_knob), else REF_<TAG>
[ -n "$REF_P" ] || eval "REF_P=\${REF_$(echo "$PT" | tr 'a-z' 'A-Z'):-}"
[ -n "$REF_W" ] || eval "REF_W=\${REF_$(echo "$WT" | tr 'a-z' 'A-Z'):-}"
utc() { date -u -d "@$1" '+%F %T' 2>/dev/null || date -u -r "$1" '+%F %T'; }
now() { date +%s; }

# the recipe: everything a resumed k20 checkpoint would otherwise inherit is given explicitly (readiness document)
# shellcheck disable=SC2206
COMMON=(--characters FOOL --ascension "$ASCENSION" --inputs-v2 --inputs-effects --inputs-fool
        --rollout "$ROLLOUT" --minibatch "$MINIBATCH" --epochs 1 --device "$DEVICE" --amp --compile "$COMPILE_MODE"
        --kick-coef 0 --kick-value-coef 0 --teacher none
        --start-mode stream --start-saves none --harvest off --macros all --overlap off
        --objective protocol --win-bonus 1.0 --acq-shaping --acq-deck-coef 0.003 --acq-relic-coef 0.01
        --acq-upgrade-coef 0.012 --boss-hp-bonus 0.1 --boss-hp-min-act 2 --cycle-cost 0.01
        --gamma 1.0 --lam 0.99 --clip 0.2 --vf-coef 0.5 --ent-coef 0.005 --max-grad-norm 0.5
        --step-cap 3000 --floor-step-cap 80 --loop-breaker off --eval-threads "$THREADS" --eval-at ''
        --best --ckpt-every 50 --ckpt-every-min 20 --keep-ckpts 6 --log-every 1
        --diag-all --ref-checkpoint "$REF_CK" --alert-stop-on-nan)
# inputs v3: part of the fixed flag list, so it reaches every trainer session (smoke and main) whatever EXTRA says
[ "$INPUTS_V3" = 1 ] && COMMON+=(--inputs-v3)
[ "$INPUTS_V4" = 1 ] && COMMON+=(--inputs-v4)
# shellcheck disable=SC2206
EXTRA_A=($EXTRA)
EXTRA_A+=("${EI_FLAGS[@]}")
alert_cmd() {   # RUN_DIR: the trainer's --alert-cmd (an argument list; the trainer shlex-splits it, no shell)
  if [ "$SYNC" = 1 ] && [ "$ALERT_DRY" != 1 ]; then
    echo "python3 $HERE/fool_alert_push.py --run $1 --key $KEY --bucket $BUCKET"
  else echo "python3 $HERE/fool_alert_push.py --run $1 --dry-run"; fi
}
main_flags() {   # the per-run part of a main session
  echo --eval-every "$EVAL_EVERY" --eval-seedset "$PRIM" --eval-at-every "$EVAL_AT_EVERY" --eval-at-seedset "$WATCH" \
       --eval-at-modes greedy-off --pin-every 100 --alert-rules "$HERE/alert-rules.json" \
       --alert-baseline-eval "$RUN/evals/baseline/$PT"
}

if [ "$DRY" = 1 ]; then
  log "dry-run: spec $SPEC (nothing is run, written or uploaded)"
  log "EI=$EI settings=$EI_JSON; stage 0 checks masked step, stream search, seconds/state and finite first imitation loss"
  log "comparison: same start checkpoint and sample seed, equal wall-clock budget, final checkpoint by deadline; network alone on periodic 512 and final set; S1 on the first 128 final games"
  log "inputs v4: $INPUTS_V4 (independent of INPUTS_V3=$INPUTS_V3)"
  log "inputs v3: $([ "$INPUTS_V3" = 1 ] && echo "ON (--inputs-v3 in every trainer session; CUDA check flags:$CUDA_FLAGS)" || echo "off")$([ -n "$EFFECT_COLS" ] && echo "; effect layout must have $EFFECT_COLS columns")"
  log "budget: $BUDGET_UNITS units at $UNITS_PER_HOUR/h from $(utc "$CREATED") UTC: money ends $(utc "$MONEY_END"), chain hard end $(utc "$HARD"), training deadline $(utc "$DL") UTC"
  log "character FOOL, ascension $ASCENSION; primary (periodic, every $EVAL_EVERY) $PRIM [tag $PT], watch (fixed-endpoint, every $EVAL_AT_EVERY) $WATCH [tag $WT]; final-only A/B set: ${AB_SET:-none}"
  log "stage 0: $([ "$START_MODE" = transplant ] && echo "transplant $STUDENT" || echo "copy the checkpoint $STUDENT") -> $START_CK; baselines $PRIM / $WATCH -> $RUN/evals/baseline/{$PT,$WT} (reference $PRIM ${REF_P:-cpu} / $WATCH ${REF_W:-cpu}, tolerance ${BASE_TOL:-0.03}); smoke $SMOKE to $SMOKE_TARGETS"
  MS=$(( CREATED + 3600 )); log "stage 1 (main start assumed at creation + 1 h = $(utc "$MS") UTC): W to update $((START_UPDATE + WARM_U)) at lr $WARM_LR"
  cum=0
  for e in $LR_PLAN; do
    lr=${e%%:*}; fr=${e#*:}
    cum=$(awk -v c="$cum" -v f="$fr" 'BEGIN { print c + f }')
    end=$(awk -v s="$MS" -v d="$DL" -v c="$cum" 'BEGIN { printf "%d", s + c * (d - s) }')
    log "  phase lr $lr until $(utc "$end") UTC"
  done
  log "first main session: $TRAIN $RUN $THREADS $ENVS ${COMMON[*]} $(main_flags) --alert-cmd \"$(alert_cmd "$RUN")\" --max-updates $((START_UPDATE + WARM_U)) --lr $WARM_LR --max-hours H ${EXTRA_A[*]+${EXTRA_A[*]}}"
  [ -n "$AB_SET" ] && log "stage 2 first: the newest checkpoint and the start on $AB_SET (paired, final only)"
  log "stage 2: final evals of the newest checkpoint on $PRIM and $WATCH, compare with the baselines, fool_report.py, upload, final/DONE"
  if [ -n "$SEARCH_FINAL" ]; then
    log "stage 0: CPU/$DEVICE fight-search agreement check ($SEARCH_FINAL, four boss decisions, >=75%)"
    log "stage 2 last: SEARCH_FINAL=$SEARCH_FINAL, first $SEARCH_FINAL_GAMES games of $AB_SET, cap ${SEARCH_FINAL_S}s within remaining budget, device $DEVICE, chunks of 16 -> evals/final/ab-final-search"
  else
    log "stage 2 last: SEARCH_FINAL=empty (off), SEARCH_FINAL_GAMES=$SEARCH_FINAL_GAMES, SEARCH_FINAL_S=$SEARCH_FINAL_S"
  fi
  finish "dry-run"; exit 0
fi

SLOG=$RUN.sessions.log; FLOG=$RUN.final.log; PIDF=$RUN.trainer.pid; SYNCPIDF=$RUN.gcs_sync.pid
TO=$(command -v timeout || true)
tlimit() { local s=$1; shift; if [ -n "$TO" ]; then "$TO" -k 30 "$s" "$@"; else "$@"; fi; }
SETSID=""; if command -v setsid > /dev/null 2>&1 && setsid -w true 2>/dev/null; then SETSID="setsid -w"; fi
SETSID_BG=""; command -v setsid > /dev/null 2>&1 && SETSID_BG=setsid
left_to() { echo $(( $1 - $(now) )); }
capped() {   # SECONDS: min(SECONDS, time left to the hard end - 60)
  local l=$(( HARD - $(now) - 60 )); [ "$l" -lt "$1" ] && echo "$l" || echo "$1"
}
hours_until() { awk -v e="$1" -v n="$(now)" -v m="$START_MARGIN_S" 'BEGIN { printf "%.3f", (e - n - m) / 3600 }'; }
fmin() { awk -v a="$1" -v b="$2" 'BEGIN { print (a + 0 < b + 0) ? a : b }'; }
ge() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a + 0 >= b + 0) }'; }
fsize() { if [ -f "$1" ]; then wc -c < "$1" | tr -d ' '; else echo 0; fi; }
status_update() {
  python3 -I - "${1:-$RUN}/status.json" <<'PY'
import json, sys
try:
    print(int(json.load(open(sys.argv[1])).get("update") or 0))
except Exception:
    print(0)
PY
}
kill_tree() { if [ -n "$SETSID" ] && kill "-$2" -- "-$1" 2>/dev/null; then return 0; fi
  pkill "-$2" -P "$1" 2>/dev/null; kill "-$2" "$1" 2>/dev/null; }
stop_trainer() {
  local p; p=$(cat "$PIDF" 2>/dev/null) || return 0
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 0
  log "stopping trainer pid $p"; kill_tree "$p" TERM; sleep 5; kill -0 "$p" 2>/dev/null && kill_tree "$p" KILL
  rm -f "$PIDF"
}
upload() { [ "$SYNC" = 1 ] || return 0
  local t; t=$(capped "$UPLOAD_TO_S"); [ "$t" -ge 30 ] || { log "no time left for an upload"; return 1; }
  tlimit "$t" $UPLOAD --key "$KEY" --bucket "$BUCKET" --run "$RUN" "$@" >> "$FLOG" 2>&1 < /dev/null; }
on_exit() {
  local rc=$?
  [ "$FINISHED" = 1 ] && return
  trap '' TERM INT HUP
  stop_trainer
  if [ "$SYNC" = 1 ] && [ -d "$RUN" ]; then
    mkdir -p "$RUN/final"
    echo "chain exited abnormally (rc $rc) at $(date -u '+%F %T') UTC, update $(status_update)" > "$RUN/final/ABORTED"
    tlimit 120 $UPLOAD --key "$KEY" --bucket "$BUCKET" --run "$RUN" final >> "$FLOG" 2>&1 < /dev/null \
      && log "uploaded final/ABORTED" || log "final/ABORTED upload failed"
    # the search records exist nowhere else: an aborted run must not lose them with the machine
    if [ -f "$RUN/ei-outcomes.jsonl.gz" ]; then
      tlimit 120 $UPLOAD --key "$KEY" --bucket "$BUCKET" --run "$RUN" ei-outcomes.jsonl.gz >> "$FLOG" 2>&1 < /dev/null \
        && log "uploaded ei-outcomes.jsonl.gz" || log "ei-outcomes upload failed"
    fi
  fi
  finish "chain exited abnormally (rc $rc)"
}
trap on_exit EXIT
trap 'exit 143' TERM INT HUP

mkdir -p "$RUN/checkpoints" "$RUN/evals/baseline" "$STS/start" 2>/dev/null || mkdir -p "$RUN/checkpoints" "$RUN/evals/baseline"
cp "$SPEC" "$RUN/line.env" 2>/dev/null || true
# the derived values the VM-side checkers read from RUN/line.env (the spec itself does not need them)
{ echo "SMOKE_END=$SMOKE_END"; echo "EVAL_SET=$PRIM"; echo "EVAL_AT_SET=$WATCH"; echo "ASCENSION=$ASCENSION"; } >> "$RUN/line.env" 2>/dev/null || true
unset STS2_GAME_VERSION STS2SIM_GAME_VERSION STS2_FOOL_LOCKED     # v0.113.0 default rules, Fool unlocked
export STS2VEC_AOT_LIB="$BUNDLE/lib/Sts2Sim.Vec.so" STS2VEC_SEEDSETS="$BUNDLE/seedsets" STS2_EFFECTS_DIR="$BUNDLE/effects/v0.113.0"
LAST_STATUS=0
push_status() {   # [force]: fool-status.{json,txt} + the small control files to the bucket (at most every STATUS_EVERY_S)
  [ "${1:-}" = force ] || [ $(( $(now) - LAST_STATUS )) -ge "$STATUS_EVERY_S" ] || return 0
  LAST_STATUS=$(now)
  python3 -I "$HERE/fool_status.py" "$RUN" --line-env "$RUN/line.env" --stage "${STAGE:-?}" >> "$FLOG" 2>&1 || true
  tail -n 400 "$RUN.chain.log" > "$RUN/chain-tail.log" 2>/dev/null || true
  local f l=()
  for f in fool-status.json fool-status.txt alerts.jsonl alerts-pushed.jsonl guard.jsonl phase.json phases.jsonl \
           stage0.json stage0-ei.json stage0-search.json chain-tail.log line.env; do [ -f "$RUN/$f" ] && l+=("$f"); done
  [ ${#l[@]} -gt 0 ] && { upload "${l[@]}" || log "status upload failed (next try in $STATUS_EVERY_S s)"; }
  return 0
}
start_sync() {
  [ "$SYNC" = 1 ] || return 0
  if [ -f "$SYNCPIDF" ] && kill -0 "$(cat "$SYNCPIDF")" 2>/dev/null; then return 0; fi
  $SETSID_BG nohup python3 "$HERE/gcs_sync.py" --key "$KEY" --bucket "$BUCKET" --prefix runs --run "$RUN" \
    --interval 60 --min-age 60 >> "$RUN.gcs_sync.log" 2>&1 < /dev/null &
  echo $! > "$SYNCPIDF"; log "started gcs_sync for $RUN (pid $(cat "$SYNCPIDF"))"
}
ensure_wheels() {
  [ "$EV" = "$EV_DEFAULT" ] || return 0
  python3 -c 'import sts2train, sts2vec' > /dev/null 2>&1 && return 0
  log "installing the bundle wheels"
  { tlimit 600 python3 -m pip install --quiet -r "$BUNDLE/requirements-colab.txt" && tlimit 300 python3 -m pip install \
      --quiet --no-deps --force-reinstall "$BUNDLE"/wheels/sts2vec-*.whl "$BUNDLE"/wheels/sts2train_smoke-*.whl; } \
    >> "$FLOG" 2>&1 < /dev/null || { log "wheel install failed (see $FLOG)"; return 1; }
}
run_eval() {   # OUT CHECKPOINT SEEDSET LIMIT_S: skip a finished one, redo an interrupted one
  local out=$1 ck=$2 set=$3 b; b=$(capped "$4")
  if [ -f "$out/report.json" ]; then log "eval $out: report exists"; return 0; fi
  if [ "$b" -lt 60 ]; then log "eval $out: only $b s before the hard end: skipped"; return 1; fi
  rm -rf "$out"; log "eval $out ($set, ${ck##*/}, at most $b s)"
  echo "=== $(date -u '+%F %T') eval $out" >> "$FLOG"
  # shellcheck disable=SC2086
  tlimit "$b" $EV eval --out "$out" --threads "$THREADS" --device "$DEVICE" --seedset "$set" --checkpoint "$ck" \
    --policy greedy --loop-breaker off --macros all >> "$FLOG" 2>&1 < /dev/null; local rc=$?
  [ $rc -eq 0 ] && [ -f "$out/report.json" ] && return 0
  log "eval $out failed or timed out (rc $rc, see $FLOG)"; return 1
}
if [ "$SYNC" = 1 ]; then
  tlimit 120 $UPLOAD --key "$KEY" --bucket "$BUCKET" --run "$RUN" --clear-markers >> "$FLOG" 2>&1 < /dev/null \
    || log "could not clear old final/DONE / final/ABORTED markers"
  start_sync
fi
rm -f "$RUN/final/ABORTED"
log "start: run $RUN, bundle $BUNDLE; budget $BUDGET_UNITS units at $UNITS_PER_HOUR/h from $(utc "$CREATED") UTC;" \
    "training deadline $(utc "$DL"), hard end $(utc "$HARD") UTC; update $(status_update)"
[ "$(now)" -lt "$HARD" ] || { log "the hard end has passed: nothing to do"; finish "budget exhausted before the start"; exit 0; }

# ================================================================================================ stage 0
STAGE=0
s0_fail() { log "STAGE 0 FAILED: $*"; echo "stage 0 failed: $*" > "$RUN/final_reason.txt"; push_status force
  echo "stage 0 failed: $*" > "$RUN/STAGE0_FAIL"; rm -f "$RUN/STAGE0_PASS"
  mkdir -p "$RUN/final"; echo "stage 0 failed: $*" > "$RUN/final/stop_reason.txt"
  python3 -I "$HERE/fool_report.py" "$RUN" --line-env "$RUN/line.env" >> "$FLOG" 2>&1 || true
  [ "$SYNC" = 1 ] && { upload final stage0.json stage0-ei.json stage0-search.json || true; upload --done || true; }
  finish "stage 0 failed ($*)"; exit 1; }
ei_check() {
  [ "$EI" = 1 ] || return 0
  local b; b=$(capped 600)
  [ "$b" -ge 60 ] || s0_fail "no time for EI GPU check"
  if ! python3 -I -c 'import json,sys; x=json.load(open(sys.argv[1])); assert x["ok"] and x["device"]==sys.argv[2] and x["settings"]==json.loads(sys.argv[3])' \
       "$RUN/stage0-ei.json" "$DEVICE" "$EI_JSON" 2>/dev/null; then
    tlimit "$b" $EI_CHECK --checkpoint "$START_CK" --out "$RUN/stage0-ei.json" --device "$DEVICE" \
      --threads "$THREADS" --settings "$EI_JSON" >> "$FLOG" 2>&1 < /dev/null || s0_fail "EI GPU check"
  fi
  # The measured search cost seeds the main run's share controller, including on resume.
  python3 -I - "$RUN/stage0.json" "$RUN/stage0-ei.json" <<'PYSTAGE'
import json, os, sys
from pathlib import Path
p = Path(sys.argv[1])
x = json.loads(p.read_text()) if p.exists() else {}
# keep what the smoke check added (its counts) when the probe result is written again on resume
x['expert_iteration'] = {**(x.get('expert_iteration') or {}), **json.loads(Path(sys.argv[2]).read_text())}
t = p.with_suffix('.tmp'); t.write_text(json.dumps(x, indent=2)); os.replace(t, p)
PYSTAGE
}
search_check() {
  [ -n "$SEARCH_FINAL" ] || return 0
  local b; b=$(capped 600)
  [ "$b" -ge 60 ] || s0_fail "no time for search GPU check"
  # Run on resumes too if SEARCH_FINAL was enabled after the ordinary stage-0 pass.
  if ! python3 -I -c 'import json,sys; x=json.load(open(sys.argv[1])); assert x["ok"] and x["preset"]==sys.argv[2] and x["device"]==sys.argv[3]' \
       "$RUN/stage0-search.json" "$SEARCH_FINAL" "$DEVICE" 2>/dev/null; then
    tlimit "$b" $SEARCH_CHECK --checkpoint "$START_CK" --baseline "$RUN/evals/baseline/$PT" \
      --baseline "$RUN/evals/baseline/$WT" --preset "$SEARCH_FINAL" --device "$DEVICE" --threads "$THREADS" \
      --out "$RUN/stage0-search.json" >> "$FLOG" 2>&1 < /dev/null || s0_fail "fight-search GPU check"
    python3 -I -c 'import json,sys; assert json.load(open(sys.argv[1]))["ok"]' "$RUN/stage0-search.json" \
      || s0_fail "fight-search GPU check report"
  fi
}
if [ ! -f "$RUN/STAGE0_PASS" ]; then
  ensure_wheels || s0_fail "wheel install"
  # ---- P: the converted start
  if [ ! -s "$START_CK" ] && [ "$START_MODE" = checkpoint ]; then
    [ -s "$STUDENT" ] || s0_fail "start checkpoint $STUDENT missing"
    log "P: start = the checkpoint $STUDENT as it is (no conversion; it has every input set)"
    mkdir -p "$STS/start"; cp "$STUDENT" "$REF_CK" && cp "$REF_CK" "$START_CK" || s0_fail "copying $STUDENT"
    log "P: start checkpoint $START_CK ($(fsize "$START_CK") bytes)"
  fi
  # a run-1 checkpoint carries run 1's best_eval (fool-a0, 0.78): the trainer keeps it on a resume unless the run
  # directory has an evals.jsonl, and an A10 evaluation would then never beat it (no best.pt). An empty file makes the
  # resume recompute the best from this run's own rows (none yet).
  [ "$START_MODE" = checkpoint ] && [ ! -e "$RUN/evals.jsonl" ] && : > "$RUN/evals.jsonl"
  if [ ! -s "$START_CK" ]; then
    [ -s "$STUDENT" ] || s0_fail "student checkpoint $STUDENT missing"
    T=$STS/start; mkdir -p "$T"
    log "P: transplant-inputs / -effects / -fool of $STUDENT"
    # shellcheck disable=SC2086
    { tlimit 900 $EV transplant-inputs "$STUDENT" --out "$T/s-v2.pt" && tlimit 900 $EV transplant-effects "$T/s-v2.pt" \
        --out "$T/s-v2e.pt" && tlimit 900 $EV transplant-fool "$T/s-v2e.pt" --out "$T/s-fool.tmp.pt"; } >> "$FLOG" 2>&1 < /dev/null \
      || s0_fail "transplant (see $FLOG)"
    mv -f "$T/s-fool.tmp.pt" "$REF_CK"; cp "$REF_CK" "$START_CK"; rm -f "$T/s-v2.pt" "$T/s-v2e.pt"
    log "P: start checkpoint $START_CK ($(fsize "$START_CK") bytes)"
  fi
  [ -s "$REF_CK" ] || cp "$START_CK" "$REF_CK"
  if [ ! -f "$RUN/stage0-cuda.json" ] || ! grep -q '"ok": true' "$RUN/stage0-cuda.json"; then
    # shellcheck disable=SC2086
    tlimit 600 $CUDA_CHECK "$START_CK" --out "$RUN/stage0-cuda.json" --device "$DEVICE" $CUDA_FLAGS >> "$FLOG" 2>&1 < /dev/null \
      || log "P: CUDA load check failed (stage 0 will fail on it; see $FLOG)"
  fi
  run_eval "$RUN/evals/baseline/$PT" "$START_CK" "$PRIM" "$PREP_EV_S" || s0_fail "baseline evaluation on $PRIM"
  run_eval "$RUN/evals/baseline/$WT" "$START_CK" "$WATCH" "$PREP_EV_S" || s0_fail "baseline evaluation on $WATCH"
  search_check
  ei_check
  push_status force
  # ---- S: the GPU smoke (two sessions, the second a resume)
  log "S: smoke $SMOKE: $START_UPDATE -> $SMOKE_TARGETS (one session per target, each a resume of the one before)"
  rm -rf "$SMOKE"; mkdir -p "$SMOKE/checkpoints"; cp "$START_CK" "$SMOKE/checkpoints/"
  PROBE='{"cooldown_s": 1800, "rules": [{"name": "ref_kl_high", "enabled": false}, {"name": "stage0_probe", "type": "above", "field": "update", "threshold": 0, "for": 1, "cooldown_s": 1000000000}]}'
  for mu in $SMOKE_TARGETS; do
    t=$(capped "$SMOKE_SESSION_S"); [ "$t" -ge 300 ] || s0_fail "no time left for the smoke"
    echo "=== $(date -u '+%F %T') smoke session to $mu" >> "$SLOG"
    # shellcheck disable=SC2086
    tlimit "$t" $TRAIN "$SMOKE" "$THREADS" "$ENVS" "${COMMON[@]}" --eval-every "$SMOKE_EVERY" --eval-seedset "$PRIM" \
      --eval-at-every "$SMOKE_AT_EVERY" --eval-at-seedset "$WATCH" --eval-at-modes greedy-off --pin-every "$SMOKE_EVERY" \
      --diag-every "$SMOKE_EVERY" --diag-probe-every 1 --ref-every "$SMOKE_EVERY" --alert-rules "$PROBE" \
      --alert-baseline-eval "$RUN/evals/baseline/$PT" \
      --alert-cmd "$(alert_cmd "$SMOKE")" --lr "$WARM_LR" --max-updates "$mu" --max-hours 1 \
      ${EXTRA_A[@]+"${EXTRA_A[@]}"} >> "$SLOG" 2>&1 < /dev/null
    rc=$?; log "S: session to $mu ended rc $rc at update $(status_update "$SMOKE")"
    [ $rc -eq 0 ] || break
  done
  AD=""; [ "$SYNC" != 1 ] || [ "$ALERT_DRY" = 1 ] && AD=--alert-dry
  # shellcheck disable=SC2086
  python3 -I "$HERE/fool_smoke_check.py" --smoke "$SMOKE" --main "$RUN" --line-env "$RUN/line.env" \
    --expect-device "$EXPECT_DEVICE" --expect-compile "$EXPECT_COMPILE" $AD 2>&1 | while IFS= read -r l; do log "  | $l"; done
  [ "$SYNC" = 1 ] && { upload stage0.json stage0-cuda.json stage0-ei.json stage0-search.json || true; tlimit "$(capped 300)" python3 "$HERE/gcs_sync.py" \
      --key "$KEY" --bucket "$BUCKET" --prefix runs --run "$SMOKE" --min-age 0 --once >> "$RUN.gcs_sync.log" 2>&1 < /dev/null || true; }
  [ -f "$RUN/STAGE0_PASS" ] || s0_fail "smoke checks (see stage0.json)"
  log "STAGE 0 PASSED"
fi
search_check
ei_check

# ================================================================================================ stage 1
STAGE=1
[ -s "$REF_CK" ] || { [ -s "$START_CK" ] && cp "$START_CK" "$REF_CK"; }   # the monitor's reference (group C) = the start
GUARD_ACT=""; GUARD_WHY=""
guard() { python3 -I "$HERE/fool_guard.py" "$RUN" --line-env "$RUN/line.env" 2>/dev/null | tail -n 1; }
gfield() { python3 -I -c 'import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2], ""))' "$1" "$2" 2>/dev/null; }
PH_COMPILE_OFF=0; SESS_COMPILE=0
COMPILE_RE='CompiledMismatchError|vs eager.*MISMATCH|torch\._dynamo|torch\._inductor|InductorError|BackendCompilerFailed'
run_session() {   # CAP_H LR MAX_UPDATES: one trainer session with the watchdog + guard loop; rc 124 = watchdog stop
  local cap=$1 lr=$2 mu=$3 off; off=$(fsize "$SLOG")
  # shellcheck disable=SC2207
  local args=("${COMMON[@]}" $(main_flags) --alert-cmd "$(alert_cmd "$RUN")" --lr "$lr" --max-updates "$mu"
              --max-hours "$cap" ${EXTRA_A[@]+"${EXTRA_A[@]}"})
  [ "$PH_COMPILE_OFF" = 1 ] && args+=(--compile off)
  SESS_COMPILE=0; GUARD_ACT=""; GUARD_WHY=""
  echo "=== $(date -u '+%F %T') session: $TRAIN $RUN $THREADS $ENVS ${args[*]}" >> "$SLOG"
  # shellcheck disable=SC2086
  $SETSID $TRAIN "$RUN" "$THREADS" "$ENVS" "${args[@]}" >> "$SLOG" 2>&1 < /dev/null &
  local pid=$! m="$RUN/metrics.jsonl" s0 s last t_last seen=0 lim wd=0 g a
  echo "$pid" > "$PIDF"
  s0=$(fsize "$m"); last=$s0; t_last=$(now)
  while kill -0 "$pid" 2>/dev/null; do
    sleep "$WD_POLL"
    kill -0 "$pid" 2>/dev/null || break
    s=$(fsize "$m"); if [ "$s" != "$last" ]; then last=$s; t_last=$(now); [ "$s" -gt "$s0" ] && seen=1; fi
    lim=$WD_FIRST_S; [ $seen = 1 ] && lim=$WD_STALL_S
    if [ $(( $(now) - t_last )) -ge "$lim" ]; then
      log "watchdog: metrics.jsonl has not grown for $lim s (first row seen: $seen): stopping trainer pid $pid"
      wd=1; [ $seen = 0 ] && SESS_COMPILE=1
      kill_tree "$pid" TERM; sleep "$WD_GRACE"; kill -0 "$pid" 2>/dev/null && kill_tree "$pid" KILL
      break
    fi
    g=$(guard); a=$(gfield "$g" action)
    if [ -n "$a" ] && [ "$a" != ok ]; then
      GUARD_ACT=$a; GUARD_WHY="$(gfield "$g" rule): $(gfield "$g" reason)"
      log "guard: $GUARD_ACT ($GUARD_WHY): stopping trainer pid $pid (it saves a checkpoint on SIGTERM)"
      kill_tree "$pid" TERM
      local k=0; while kill -0 "$pid" 2>/dev/null && [ $k -lt 300 ]; do sleep 2; k=$((k + 2)); done
      kill -0 "$pid" 2>/dev/null && kill_tree "$pid" KILL
      break
    fi
    push_status
  done
  wait "$pid"; local rc=$?
  rm -f "$PIDF"
  local out; out=$(tail -c +$((off + 1)) "$SLOG" 2>/dev/null)
  if [ "${SKIP_INSTALL:-0}" != 1 ] && echo "$out" | grep -q "sts2train.cli train "; then export SKIP_INSTALL=1; fi
  if [ -z "$GUARD_ACT" ]; then      # a session that ended by itself (also a non-finite stop): ask the guard once
    g=$(guard); a=$(gfield "$g" action)
    if [ -n "$a" ] && [ "$a" != ok ]; then GUARD_ACT=$a; GUARD_WHY="$(gfield "$g" rule): $(gfield "$g" reason)"
      log "guard after the session: $GUARD_ACT ($GUARD_WHY)"; fi
  fi
  [ $wd = 1 ] && rc=124
  [ $rc -ne 0 ] && echo "$out" | grep -Eq "$COMPILE_RE" && SESS_COMPILE=1
  return $rc
}
phase_done() { grep -qx "$1" "$RUN/phases_done.txt" 2>/dev/null; }
end_phase() {   # NAME LR START_U WHY
  echo "$1" >> "$RUN/phases_done.txt"
  python3 -I -c 'import json,sys; print(json.dumps({"name": sys.argv[1], "lr": sys.argv[2], "start_update": int(sys.argv[3]), "end_update": int(sys.argv[4]), "why": sys.argv[5]}))' \
    "$1" "$2" "$3" "$(status_update)" "$4" >> "$RUN/phases.jsonl"
  log "$1 (lr $2): over at update $(status_update): $4"
}
run_phase() {   # NAME LR TARGET(0 = none) WINDOW_END LAST(0|1)
  # returns 0 done / window used, 10 next phase (guard), 11 stop training, 12 hard stop
  local name=$1 lr=$2 target=$3 end=$4 lastp=$5 fails=0 n=0 cap rc left sl u0 su
  PH_COMPILE_OFF=0; su=$(status_update)
  python3 -I -c 'import json,sys,time; json.dump({"name": sys.argv[1], "lr": sys.argv[2], "start_update": int(sys.argv[3]), "last": sys.argv[4] == "1", "started": int(time.time())}, open(sys.argv[5], "w"))' \
    "$name" "$lr" "$su" "$lastp" "$RUN/phase.json"
  local tt=""; [ "$target" -gt 0 ] && tt=", target update $target"
  log "$name: lr $lr from update $su, window until $(utc "$end") UTC$tt"
  push_status force
  while :; do
    if [ "$target" -gt 0 ] && [ "$(status_update)" -ge "$target" ]; then end_phase "$name" "$lr" "$su" "target reached"; return 0; fi
    cap=$(fmin "$(hours_until "$end")" "$(hours_until "$DL")")
    if ! ge "$cap" "$MIN_H"; then end_phase "$name" "$lr" "$su" "window over"; return 0; fi
    n=$((n + 1))
    if [ $n -gt "$SESSION_MAX" ]; then end_phase "$name" "$lr" "$su" "$SESSION_MAX sessions"; return 0; fi
    u0=$(status_update)
    log "$name: session $n from update $u0: --max-hours $cap (compile off: $PH_COMPILE_OFF)"
    run_session "$cap" "$lr" "$target"; rc=$?
    case "$GUARD_ACT" in
      hard_stop) end_phase "$name" "$lr" "$su" "hard stop: $GUARD_WHY"; return 12 ;;
      stop_training) end_phase "$name" "$lr" "$su" "stop: $GUARD_WHY"; echo "$GUARD_WHY" > "$RUN/stop_reason.txt"; return 11 ;;
      next_phase) end_phase "$name" "$lr" "$su" "next phase: $GUARD_WHY"; return 10 ;;
      restart) log "$name: restarting the session ($GUARD_WHY)"; continue ;;
    esac
    if [ $rc -eq 0 ]; then
      fails=0
      [ "$target" -gt 0 ] && continue
      left=$(fmin "$(hours_until "$end")" "$(hours_until "$DL")")
      if ge "$left" "$RECONT_H"; then log "$name: session ended rc 0 with $left h left: next session"; continue; fi
      end_phase "$name" "$lr" "$su" "window over"; return 0
    fi
    [ $(( $(status_update) - u0 )) -ge "$PROGRESS_U" ] && fails=0
    fails=$((fails + 1))
    log "$name: trainer failed (rc $rc, failure $fails in a row) at update $(status_update)"
    tail -n 3 "$SLOG" 2>/dev/null | cut -c1-200 | while IFS= read -r l; do log "  | $l"; done
    if [ $fails -ge 3 ]; then end_phase "$name" "$lr" "$su" "3 failures in a row"; echo "3 trainer failures in a row" > "$RUN/stop_reason.txt"; return 11; fi
    if [ "$PH_COMPILE_OFF" = 0 ] && [ "$COMPILE_MODE" != off ] && { [ "$SESS_COMPILE" = 1 ] || [ $fails -ge 2 ]; }; then
      PH_COMPILE_OFF=1; log "$name: --compile off for the rest of the phase"
    fi
    sl=$(echo $RETRY_SLEEPS | awk -v i="$fails" '{ print (i <= NF) ? $i : $NF }')
    left=$(( DL - $(now) )); [ "$left" -lt 0 ] && left=0; [ "${sl:-0}" -gt "$left" ] && sl=$left
    log "$name: retry in $sl s"; sleep "${sl:-0}"
  done
}
if [ ! -f "$RUN/TRAINING_OVER" ]; then
  [ -f "$RUN/main_start.txt" ] || now > "$RUN/main_start.txt"
  MS=$(cat "$RUN/main_start.txt")
  log "stage 1: main start $(utc "$MS") UTC, training deadline $(utc "$DL") UTC"
  R=0
  if ! phase_done W; then
    run_phase W "$WARM_LR" $((START_UPDATE + WARM_U)) "$DL" 0; R=$?
    [ $R -eq 10 ] && { R=11; echo "non-finite loss during the warm-up" > "$RUN/stop_reason.txt"; }
  fi
  NP=$(echo $LR_PLAN | wc -w | tr -d ' '); j=0; cum=0
  for e in $LR_PLAN; do
    j=$((j + 1)); lr=${e%%:*}; fr=${e#*:}
    cum=$(awk -v c="$cum" -v f="$fr" 'BEGIN { print c + f }')
    end=$(awk -v s="$MS" -v d="$DL" -v c="$cum" 'BEGIN { e = s + c * (d - s); if (e > d) e = d; printf "%d", e }')
    [ $R -ge 11 ] && break
    phase_done "M$j" && continue
    lastp=0; [ $j -eq "$NP" ] && lastp=1
    run_phase "M$j" "$lr" 0 "$end" "$lastp"; R=$?
    [ $R -eq 10 ] && [ $lastp = 1 ] && R=11
    [ $R -eq 10 ] && R=0
  done
  [ -f "$RUN/stop_reason.txt" ] || echo "training deadline / plan finished" > "$RUN/stop_reason.txt"
  echo "$(date -u '+%F %T') $(cat "$RUN/stop_reason.txt")" > "$RUN/TRAINING_OVER"
  log "stage 1 over at update $(status_update): $(cat "$RUN/stop_reason.txt")"
  [ $R -eq 12 ] && log "hard stop: the final stage runs only what fits before the hard end"
fi

# ================================================================================================ stage 2
STAGE=2
F=$RUN/evals/final; mkdir -p "$F" "$RUN/final"
cp "$RUN/stop_reason.txt" "$RUN/final/stop_reason.txt" 2>/dev/null || true
newest_ckpt() { local best="" bn=-1 f b n
  for f in "$RUN"/checkpoints/ckpt-*.pt "$RUN"/checkpoints/pinned-*.pt; do
    [ -f "$f" ] || continue; b=${f##*/}; n=${b//[!0-9]/}; n=$((10#$n)); [ $n -gt $bn ] && { bn=$n; best=$f; }
  done; echo "$best"; }
CK=$(newest_ckpt)
if [ -n "$CK" ]; then
  ensure_wheels || true
  prev=$(cat "$F/checkpoint.txt" 2>/dev/null || true)
  [ -n "$prev" ] && [ "$prev" != "$CK" ] && { log "newest checkpoint changed: redoing the final evals"; rm -rf "$F/$PT" "$F/$WT" "$F/ab-final" "$F/ab-final-search"; }
  echo "$CK" > "$F/checkpoint.txt"
  log "stage 2: final evals of ${CK##*/} (update $(status_update)); $(left_to "$HARD") s to the hard end"
  if [ -n "$AB_SET" ]; then      # the frozen final-only A/B set: newest vs start, paired on the same 512 seeds
    run_eval "$F/ab-final" "$CK" "$AB_SET" "$AB_EV_S"
    run_eval "$F/ab-start" "$REF_CK" "$AB_SET" "$AB_EV_S"     # REF_CK: the start's copy that pruning never touches
    if [ -f "$F/ab-final/report.json" ] && [ -f "$F/ab-start/report.json" ]; then
      # shellcheck disable=SC2086
      tlimit "$(capped "$AUX_TO_S")" $EV compare "$F/ab-start" "$F/ab-final" --labels start,final --json "$F/compare-ab.json" \
        > "$F/compare-ab.txt" 2>&1 < /dev/null || log "compare ab failed"
    fi
  fi
  run_eval "$F/$PT" "$CK" "$PRIM" "$EV_S"
  run_eval "$F/$WT" "$CK" "$WATCH" "$EV_S"
  for t in "$PT" "$WT"; do
    [ -f "$F/$t/report.json" ] && [ -f "$RUN/evals/baseline/$t/report.json" ] || continue
    # shellcheck disable=SC2086
    tlimit "$(capped "$AUX_TO_S")" $EV compare "$RUN/evals/baseline/$t" "$F/$t" --labels start,final --json "$F/compare-$t.json" \
      > "$F/compare-$t.txt" 2>&1 < /dev/null || log "compare $t failed"
  done
  if [ -f "$RUN/checkpoints/best.pt" ] && [ "$(capped 100000)" -gt 900 ] && ! cmp -s "$RUN/checkpoints/best.pt" "$CK"; then
    run_eval "$F/best-$PT" "$RUN/checkpoints/best.pt" "$PRIM" "$EV_S" || true
  fi
else
  log "no checkpoint: no final evals"
fi
tlimit "$(capped "$AUX_TO_S")" python3 -I "$HERE/fool_report.py" "$RUN" --line-env "$RUN/line.env" >> "$FLOG" 2>&1 < /dev/null \
  && log "report -> $RUN/final/summary.md" || log "fool_report.py failed (see $FLOG)"
push_status force
if [ "$SYNC" = 1 ]; then
  sp=$(cat "$SYNCPIDF" 2>/dev/null || true); [ -n "$sp" ] && kill "$sp" 2>/dev/null; rm -f "$SYNCPIDF"
  o=$(tlimit "$(capped "$UPLOAD_TO_S")" python3 "$HERE/gcs_sync.py" --key "$KEY" --bucket "$BUCKET" --prefix runs --run "$RUN" \
        --min-age 0 --once 2>&1 < /dev/null); printf '%s\n' "$o" >> "$RUN.gcs_sync.log"
  upload final || log "final/ upload failed"
  # the EI search records (no other upload list has them: without this they are lost with the machine)
  [ -f "$RUN/ei-outcomes.jsonl.gz" ] && { upload ei-outcomes.jsonl.gz || log "ei-outcomes upload failed"; }
else
  log "SYNC=0: no bucket upload"
fi
# All ordinary final evaluations, report inputs and the normal upload are safe before search starts.
if [ -n "$SEARCH_FINAL" ] && [ -n "$CK" ] && [ -f "$F/ab-final/report.json" ]; then
  b=$(capped "$SEARCH_FINAL_S")
  if [ "$b" -ge 10 ]; then
    log "last evaluation: $SEARCH_FINAL with fight search, first $SEARCH_FINAL_GAMES games, at most $b s"
    tlimit "$b" python3 "$HERE/fool_search_final.py" --checkpoint "$CK" --baseline "$F/ab-final" \
      --out "$F/ab-final-search" --preset "$SEARCH_FINAL" --games "$SEARCH_FINAL_GAMES" --seconds "$((b - 2))" \
      --device "$DEVICE" --threads "$THREADS" --evaluator "$SEARCH_EVAL" >> "$FLOG" 2>&1 < /dev/null \
      || log "final search failed or timed out; completed chunks and normal results retained"
    tlimit "$(capped 30)" python3 -I "$HERE/fool_report.py" "$RUN" --line-env "$RUN/line.env" >> "$FLOG" 2>&1 < /dev/null \
      || log "search summary refresh failed; ordinary summary retained"
    [ "$SYNC" = 1 ] && { upload final evals/final/ab-final-search stage0-search.json || log "search upload failed"; }
  else
    log "final search skipped: only $b s left"
  fi
fi
if [ "$SYNC" = 1 ]; then
  if upload --done; then log "uploaded runs/${RUN##*/}/final/DONE"; else log "DONE marker upload failed"; fi
fi
finish ""
exit 0

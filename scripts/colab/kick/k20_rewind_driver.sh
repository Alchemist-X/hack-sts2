#!/bin/bash
# k20_rewind_driver.sh TARGET LR_MAIN "TAIL_LRS" [TAIL_HOURS]     (Mac side; drives k20_rewind.sh on the Colab runtime sts2k)
#
# 1 guard (sts2k listed as an A100 session)   2 read-only check on the VM   3 stop + rewind, detached on the VM and
# polled   4 copy the abandoned branch's logs inside the bucket to runs/k20-kick-branch-lr3e-4/   5 start the chain
# 6 poll until the trainer is past TARGET.
# Exit: 0 training again; 2 guard; 3 check failed (nothing changed); 4 stop did not finish cleanly (chain stopped:
# inspect /content/sts2/rewind.stop.log); 5 start failed (chain stopped); 6 the chain printed a done line;
# 7 no progress within the poll window (chain left running); 8 the trainer failed after the restart (chain halted).
set -u
T=${1:?target update}; LR=${2:?LR_MAIN}; TL=${3:?TAIL_LRS}; TH=${4:-}
S=sts2k; H=colab-$S; CFG=$HOME/.config/sts2train/kick/ssh_config; COLAB=$HOME/.local/bin/colab
VM=/content/sts2; B=gs://gomoku-zero-20260816-ai-sts2train/runs; SRC=$B/k20-kick; DST=$B/k20-kick-branch-lr3e-4
A() { perl -e 'alarm shift; exec @ARGV' "$@"; }
say() { echo "$(date '+%F %T') driver: $*"; }
R() { A "$1" ssh -F "$CFG" "$H" "$2" < /dev/null; }

A 120 "$COLAB" --auth=adc sessions 2>/dev/null | grep '^\[sts2k\]' | grep -q 'A100' || { say "sts2k is not listed as an A100 session: nothing done"; exit 2; }

say "check"
o=$(R 120 "bash $VM/kick/k20_rewind.sh check $T 2>&1 | grep -v -E '^  -rw|^  d|^  total'")
echo "$o"
echo "$o" | grep -q '^REWIND-CHECK-OK$' || { say "check failed: nothing changed"; exit 3; }

say "stop + rewind to update $T (detached on the VM)"
# only the setsid command is backgrounded (with every descriptor redirected), so the ssh returns at once
R 60 "cd $VM; rm -f $VM/rewind.stop.log; setsid nohup bash $VM/kick/k20_rewind.sh stop $T $LR '$TL' $TH > $VM/rewind.stop.log 2>&1 < /dev/null & echo launched" || say "the launch ssh returned non-zero: polling the VM log anyway"
ok=0; o=""
for i in $(seq 1 36); do
  sleep 10
  o=$(R 60 "cat $VM/rewind.stop.log 2>/dev/null")
  if echo "$o" | grep -q '^REWIND-STOP-OK$'; then ok=1; break; fi
  if echo "$o" | grep -q '^REWIND-ABORT$'; then break; fi
done
echo "$o"
[ $ok = 1 ] || { say "the stop did not finish cleanly: the chain is stopped or in an unknown state: inspect $VM/rewind.stop.log"; exit 4; }

# the logs of the abandoned branch as the bucket has them now (at most ~2 min behind the stop); the complete copies
# stay on the VM under /content/sts2/branch-lr3e-4/ and are fetched after the restart. This must finish before the
# start: the resumed trainer cuts the logs back to TARGET and the mirror then uploads the cut files.
say "copying the abandoned branch's logs inside the bucket"
A 900 gcloud storage cp "$SRC/metrics.jsonl" "$SRC/evals.jsonl" "$SRC/episodes.jsonl" "$SRC/config.json" "$SRC/train.log" "$SRC/line.env" "$DST/" < /dev/null 2>&1 | tail -n 2
A 120 gcloud storage cat "$DST/metrics.jsonl" < /dev/null 2>/dev/null | tail -n 1 | python3 -I -c 'import json, sys
try:
    d = json.loads(sys.stdin.read()); print("archived metrics end at update", d.get("update"), "lr", d.get("lr"))
except Exception as e:
    print("archived metrics unreadable:", e)'

say "start"
o=$(R 120 "bash $VM/kick/k20_rewind.sh start 2>&1")
echo "$o"
echo "$o" | grep -q '^REWIND-START-OK$' || { say "start failed: the chain is NOT running: inspect"; exit 5; }

say "polling the restarted chain"
for i in $(seq 1 40); do
  sleep 20
  o=$(R 60 "tail -n 5 $VM/runs/k20-kick.chain.log; python3 -I -c 'import json; d = json.load(open(\"$VM/runs/k20-kick/status.json\")); print(\"STATUS\", d.get(\"state\"), d.get(\"update\"), d.get(\"session\"))'")
  u=$(echo "$o" | awk '/^STATUS/ { print $3 }'); stt=$(echo "$o" | awk '/^STATUS/ { print $2 }')
  echo "$(date '+%T') status $stt update $u | $(echo "$o" | grep -v '^STATUS' | tail -n 1 | cut -c1-220)"
  if echo "$o" | grep -v '^STATUS' | tail -n 1 | grep -q ': done$'; then say "the chain log ends in a done line"; echo "$o"; exit 6; fi
  if echo "$o" | grep -q -E 'trainer failed|training over at update|final evals:'; then
    echo "$o"; say "the trainer failed after the restart: halting the chain (no done line)"
    R 240 "bash $VM/kick/k20_rewind.sh halt 2>&1; tail -n 30 $VM/runs/k20-kick.sessions.log | cut -c1-400"
    exit 8
  fi
  if [ "$stt" = running ] && [ "${u:-0}" -gt "$T" ] 2>/dev/null; then
    say "training again: update $u"
    R 60 "cat $VM/runs/k20-kick.chain.log; echo '--- trainer session log (resume lines)'; grep -n -E 'resum|kick|teacher|lr |dropp|session' $VM/runs/k20-kick.sessions.log | tail -n 14 | cut -c1-330; echo '--- last metrics row'; tail -n 1 $VM/runs/k20-kick/metrics.jsonl | python3 -I -c 'import json, sys; d = json.loads(sys.stdin.read()); print({k: d.get(k) for k in (\"update\", \"session\", \"lr\", \"kick_coef\", \"kick_value_coef\", \"kick_agree\", \"kick_kl\", \"entropy\", \"approx_kl\", \"progress_mean\", \"episodes\")})'; ls $VM/runs/k20-kick/checkpoints | tr '\n' ' '"
    exit 0
  fi
done
say "no progress within the poll window: the chain is left running: inspect"; exit 7

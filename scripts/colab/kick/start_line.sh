#!/bin/bash
# start_line.sh LAUNCHER DRIVER_LOG — start a launcher on a Colab runtime unless one is already running; the pgrep pattern
# cannot match this script's own command line (the lesson of 2026-11-06: an inline ssh "bash -c" that both checks and
# starts "bash launch_x.sh" matches itself and reports already-running).
L=${1:?launcher}; D=${2:?driver log}
cd /content/sts2 || exit 1
if pgrep -f "bash ${L%.sh}[.]sh" > /dev/null; then echo "already running: $(pgrep -af "bash ${L%.sh}[.]sh")"; exit 0; fi
[ -f "$D" ] && mv -f "$D" "$D.$(date -u +%H%M%S).old"
setsid nohup bash "$L" > "$D" 2>&1 < /dev/null &
sleep 3
echo "started: $(pgrep -af "bash ${L%.sh}[.]sh")"; tail -3 "$D"

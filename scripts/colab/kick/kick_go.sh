#!/bin/bash
# kick_go.sh — the launcher start_line.sh starts (`bash /content/sts2/start_line.sh kick_go.sh <RUN>.chain.log`):
# runs kick_chain.sh on /content/sts2/line.env as a child (not exec, so start_line.sh's `pgrep "bash kick_go[.]sh"`
# keeps finding it). kick_chain.sh ends every path with a ": done" line; should it die without one (SIGKILL), this
# prints the terminal line instead, so the Tokyo keepalive still stops the runtime.
set -u
STS=${STS:-/content/sts2}; SPEC=${SPEC:-$STS/line.env}
bash "$STS/kick/kick_chain.sh" "$SPEC"; rc=$?
TAG=$(. "$SPEC" 2>/dev/null; echo "${TAG:-k20}")
LOG=$(readlink "/proc/$$/fd/1" 2>/dev/null || true)
if [ -z "$LOG" ] || ! tail -n 1 "$LOG" 2>/dev/null | grep -q ": done$"; then
  echo "$(date -u '+%F %T') kick-$TAG: chain ended without its last line (rc $rc): done"
fi
exit $rc

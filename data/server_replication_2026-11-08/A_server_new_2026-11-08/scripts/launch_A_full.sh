#!/usr/bin/env bash
# Detached launcher for run_A_full.sh.
#
#   cp key to ~/.strata_key && chmod 600 ~/.strata_key
#   ROUNDS=8 ./launch_A_full.sh
#
# It keeps the machine awake with systemd-inhibit, detaches the run with
# setsid/nohup so an SSH disconnect cannot kill it, and writes a log/PID.
# The key is read from ~/.strata_key (or $STRATA_KEY_FILE) and is never put on
# the command line or printed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

ROUNDS="${ROUNDS:-8}"
KEY_FILE="${STRATA_KEY_FILE:-$HOME/.strata_key}"
LOG_DIR="$HERE/logs"
mkdir -p "$LOG_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
LOG="$LOG_DIR/A_full_$STAMP.log"
PIDFILE="$LOG_DIR/A_full_$STAMP.pid"

if [[ -z "${STRATA_API_KEY:-}" ]]; then
  if [[ ! -f "$KEY_FILE" ]]; then
    echo "STRATA_API_KEY is not set and $KEY_FILE does not exist" >&2
    echo "Create it with:  printf '%s\\n' 'YOUR_KEY' > ~/.strata_key && chmod 600 ~/.strata_key" >&2
    exit 2
  fi
  mode="$(stat -c '%a' "$KEY_FILE")"
  if [[ "$mode" != "600" && "$mode" != "400" ]]; then
    echo "warning: $KEY_FILE mode is $mode (recommended 600)" >&2
  fi
fi

ENVFILE="$(mktemp "$LOG_DIR/.env.XXXXXX")"
chmod 600 "$ENVFILE"
trap 'rm -f "$ENVFILE"' EXIT
{
  echo "# temporary environment for the A rerun; deleted by the child"
  if [[ -n "${STRATA_API_KEY:-}" ]]; then
    printf 'export STRATA_API_KEY=%q\n' "$STRATA_API_KEY"
  else
    # accept either a raw key line or an "export STRATA_API_KEY=..." line
    first="$(grep -m1 -E '^[[:space:]]*(export[[:space:]]+)?STRATA_API_KEY=' "$KEY_FILE" || true)"
    if [[ -n "$first" ]]; then
      line="${first#export }"
      printf 'export %s\n' "$line"
    else
      key="$(grep -m1 -v -E '^[[:space:]]*(#|$)' "$KEY_FILE")"
      if [[ -z "$key" ]]; then
        echo "no key found in $KEY_FILE" >&2
        rm -f "$ENVFILE"
        exit 2
      fi
      printf 'export STRATA_API_KEY=%q\n' "$key"
    fi
  fi
  printf 'export ROUNDS=%q\n' "$ROUNDS"
} > "$ENVFILE"

# The child sources the env file, deletes it, then execs the runner.
CHILD="source '$ENVFILE'; rm -f '$ENVFILE'; cd '$HERE'; exec ./run_A_full.sh"

if command -v systemd-inhibit >/dev/null 2>&1; then
  setsid nohup systemd-inhibit \
    --what=idle:sleep:handle-lid-switch \
    --why="A full rerun (TOKEN-and-BIT)" \
    -- bash -c "$CHILD" > "$LOG" 2>&1 &
else
  setsid nohup bash -c "$CHILD" > "$LOG" 2>&1 &
fi

sleep 2
CHILD_PID="$(pgrep -n -f "run_A_full.sh" || true)"
if [[ -z "$CHILD_PID" ]]; then
  echo "runner did not start; see $LOG" >&2
  tail -20 "$LOG" >&2 || true
  exit 1
fi
echo "$CHILD_PID" > "$PIDFILE"

echo "started detached"
echo "pid:  $CHILD_PID"
echo "log:  $LOG"
echo "tail: tail -f '$LOG'"

#!/usr/bin/env bash
# Watchdog: keep the locked rerun alive until A and B each have 40,000 cells.
# Started as a systemd --user service so it survives the shell/session.
set -uo pipefail
cd "$(dirname "$0")/.."

TAG="${TAG:-10.31_locked_q8_clean}"
OUT="results/raw/$TAG"
LOG="logs/${TAG}_watchdog.log"
mkdir -p logs

echo "$(date -Iseconds) watchdog start TAG=$TAG" >> "$LOG"
while true; do
  a=$(find "$OUT/A_fixed_tokens" -name '*.json' 2>/dev/null | wc -l)
  b=$(find "$OUT/B_fixed_semantic_length" -name '*.json' 2>/dev/null | wc -l)

  if [ "$a" -ge 40000 ] && [ "$b" -ge 40000 ]; then
    echo "$(date -Iseconds) complete A=$a B=$b" >> "$LOG"
    exit 0
  fi

  if ! pgrep -f "scripts/run_locked.sh" >/dev/null 2>&1 \
     && ! pgrep -f "scripts.run_benchmark" >/dev/null 2>&1; then
    echo "$(date -Iseconds) restarting A=$a B=$b" >> "$LOG"
    setsid nohup env SKIP_LOCK=1 TAG="$TAG" ./scripts/run_locked.sh \
      >> "logs/${TAG}_driver.log" 2>&1 < /dev/null &
  fi

  sleep 60
done

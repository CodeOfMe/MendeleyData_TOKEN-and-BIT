#!/usr/bin/env bash
# Full A-cell rerun: 6, 8, or 9 complete rounds, one continuous session.
#
#   export STRATA_API_KEY=...
#   ROUNDS=8 ./run_A_full.sh     # matches the configured A, ~3.8 h
#   ROUNDS=9 ./run_A_full.sh     # also clears Holm, ~4.4 h
#   ROUNDS=6 ./run_A_full.sh     # preregistered minimum, ~3 h
#
# The script will:
#   1. retry the 3-minute preflight until the server is really idle and the
#      engine fingerprint matches the baseline capture
#   2. start the 1 Hz /metrics poller and the read-only long-request watchdog
#   3. run the full A rerun with --no-probe
#   4. stop the poller/watchdog, analyze, and validate the run
#
# Run inside tmux/screen or via launch_A_full.sh; it takes 3-4.5 hours.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
ROOT="$(cd "$HERE/../.." && pwd)"

: "${STRATA_API_KEY:?export STRATA_API_KEY first}"

ROUNDS="${ROUNDS:-8}"
if [[ "$ROUNDS" != "6" && "$ROUNDS" != "8" && "$ROUNDS" != "9" ]]; then
  echo "ROUNDS must be 6, 8, or 9 (got: $ROUNDS)" >&2
  exit 2
fi
PREFLIGHT_RETRIES="${PREFLIGHT_RETRIES:-10}"

STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="runs/11.8.bit.rerun.A.$STAMP"
CAP="$ROOT/captures/11.8.bit.rerun.A.$STAMP"
STOPFILE="$OUT.stop"
WATCHLOG="$OUT.watch.jsonl"
TMP_CFG="$(mktemp "$HERE/.rerun.XXXXXX.json")"
trap 'rm -f "$TMP_CFG"' EXIT

python3 - "$ROUNDS" "$TMP_CFG" <<'PY'
import json, sys
rounds = int(sys.argv[1]); out = sys.argv[2]
cfg = json.load(open('config.blocks.strata.A.rerun.json'))
cfg['cells'][0]['rounds'] = rounds
json.dump(cfg, open(out, 'w'), ensure_ascii=False, indent=2)
PY

if [[ "${DRY_RUN:-0}" == "1" ]]; then
  python3 block_runner.py --config "$TMP_CFG" --out /tmp/opencode/bitcheck/dry_A_full --dry-run
  exit 0
fi

if [[ "${SKIP_PREFLIGHT:-0}" != "1" ]]; then
  echo "== preflight (3 min per attempt, up to $PREFLIGHT_RETRIES attempts) =="
  attempt=0
  until python3 preflight_strata.py --minutes 3 --interval 5; do
    attempt=$((attempt + 1))
    if [[ "$attempt" -ge "$PREFLIGHT_RETRIES" ]]; then
      echo "server did not become idle after $attempt attempts; refusing to start" >&2
      exit 1
    fi
    echo "not ready; retry $attempt/$PREFLIGHT_RETRIES in 120 s"
    sleep 120
  done
fi

echo "== full A rerun: $OUT (rounds=$ROUNDS) =="
echo "started: $(date -Is)"

python3 strata_metrics_poller.py \
  --url https://<SERVER_HOST>/metrics \
  --out "$CAP" --interval 1.0 --timeout 20 \
  --stop-file "$STOPFILE" &
POLLER=$!

python3 watch_strata.py \
  --url https://<SERVER_HOST>/metrics \
  --out "$WATCHLOG" \
  --stop-file "$STOPFILE" \
  --interval 10 &
WATCHER=$!

sleep 2
if ! kill -0 "$POLLER" 2>/dev/null; then
  echo "metrics poller failed to stay up; see $CAP" >&2
  exit 1
fi
if ! kill -0 "$WATCHER" 2>/dev/null; then
  echo "watchdog failed to stay up; see $WATCHLOG" >&2
  exit 1
fi

cleanup() {
  touch "$STOPFILE" 2>/dev/null || true
  wait "$POLLER" 2>/dev/null || true
  wait "$WATCHER" 2>/dev/null || true
}
trap cleanup EXIT

python3 block_runner.py \
  --config "$TMP_CFG" \
  --out "$OUT" \
  --no-probe

cleanup
trap - EXIT

echo "== analyze =="
python3 analyze_strata.py --run "$OUT" --capture "$CAP" --out "$OUT/analysis"

echo "== validate =="
python3 validate_A_run.py --run "$OUT" --capture "$CAP" --json | tee "$OUT/validation.json"

echo
echo "run:     $OUT"
echo "capture: $CAP"
echo "summary: $OUT/analysis/block_summary.csv"
echo "checks:  $OUT/validation.json"
echo "watch:   $WATCHLOG"

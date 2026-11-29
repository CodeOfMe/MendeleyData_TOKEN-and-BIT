#!/usr/bin/env bash
# Locked-clock, sequential, one-model-at-a-time clean rerun.
#
# Naming convention (date + English descriptor):
#   TAG=10.31_locked_q8_clean
#   dataset dir : results/raw/$TAG/
#   log         : logs/$TAG_run.log
#   derived     : derived/$TAG_all_runs.csv (plus canonical copies for scripts)
#   figures     : figures/$TAG_fig*.pdf
#
# Usage:
#   ./scripts/run_locked.sh                    # asks sudo, then runs all 5
#   SKIP_LOCK=1 ./scripts/run_locked.sh        # no sudo; profile + warmup only
#   MODELS="granite4:350m-h" ./scripts/run_locked.sh
#   TAG=10.31_test ./scripts/run_locked.sh     # override the prefix
set -euo pipefail
cd "$(dirname "$0")/.."
unset ALL_PROXY all_proxy

TAG="${TAG:-10.31_locked_q8_clean}"
OUT="${OUT:-$TAG}"
LOG="logs/${TAG}_run.log"
WARMUP_SECONDS="${WARMUP_SECONDS:-300}"
POST_SECONDS="${POST_SECONDS:-15}"
EXTRA_ARGS="${EXTRA_ARGS:-}"
REQUIRE_MEM="${REQUIRE_MEM:-0}"
MEM_FLAG=""
[ "$REQUIRE_MEM" = "1" ] && MEM_FLAG="--require-mem"
MODELS_STR="${MODELS:-granite4:350m-h,LiquidAI/lfm2.5-350m:latest,qwen3:0.6b-q8,qwen3.5:0.8b,llama3.2:1b}"
IFS=',' read -r -a MODELS <<< "$MODELS_STR"

mkdir -p "results/raw/$OUT" "logs"
echo "tag      : $TAG"
echo "out-dir  : results/raw/$OUT"
echo "log      : $LOG"
echo "models   : ${MODELS[*]}"

# ---------------------------------------------------------------- 0) metadata
{
  echo "# Clean rerun metadata — $TAG"
  echo
  echo "- date: $(date -Iseconds)"
  echo "- host: $(cat /sys/class/dmi/id/product_name 2>/dev/null || echo unknown)"
  echo "- GPU: $(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader)"
  echo "- platform profile: $(powerprofilesctl get 2>/dev/null || echo n/a)"
  echo "- models: ${MODELS[*]}"
  echo "- decoding: temperature=0.0, top_p=1.0, top_k=1, seed=42"
  echo "- context: num_ctx=4096; num_predict=1024 (non-thinking) / 4096 (thinking)"
  echo "- repeats: 5; warmup: 300 s per model; keep_alive=5m; timeout=600 s"
  echo "- clock target: mem=8001 MHz, SM=1890 MHz (if -lgc/-lmc succeed)"
  echo "- output naming: ${TAG}_*"
} > "results/raw/$OUT/${TAG}_RUN_META.md"

# ------------------------------------------------------------ 1) power profile
if command -v powerprofilesctl >/dev/null 2>&1; then
  powerprofilesctl set performance || echo "WARN: could not set performance profile"
  echo "platform profile: $(powerprofilesctl get)"
fi

# ------------------------------------------------------- 2) optional clock lock
if [[ "${SKIP_LOCK:-0}" != "1" ]]; then
  echo "Requesting sudo for clock lock (you may be prompted)..."
  sudo nvidia-smi -pm 1 || true
  sudo nvidia-smi -lgc 1890,1890 || echo "WARN: -lgc failed"
  sudo nvidia-smi -lmc 8001,8001 || echo "WARN: -lmc failed/unupported"
else
  echo "SKIP_LOCK=1: relying on performance profile + 300 s warmup"
fi

nvidia-smi -q -d CLOCK,POWER > "results/raw/$OUT/${TAG}_clock_setup.txt" 2>&1 || true

# ------------------------------------------------ 3) single resident model
reset_models() {
  local x i n
  for x in "${MODELS[@]}"; do ollama stop "$x" >/dev/null 2>&1 || true; done
  for i in $(seq 1 30); do
    n=$(curl -s http://localhost:11434/api/ps \
        | python3 -c 'import sys,json; print(len(json.load(sys.stdin).get("models",[])))' 2>/dev/null || echo 1)
    if [ "$n" = "0" ]; then echo "[reset] all models unloaded"; return 0; fi
    sleep 1
  done
  echo "WARN: models still resident:"; ollama ps
}

# ------------------------------------------- 4) sequential per-model A then B
for m in "${MODELS[@]}"; do
  echo "============================================================"
  echo "MODEL: $m"
  echo "============================================================"

  reset_models

  echo "[pre] ${WARMUP_SECONDS} s warmup + clock/TPS gate"
  if ! python3 scripts/clock_probe.py --model "$m" --seconds "$WARMUP_SECONDS" $MEM_FLAG; then
    echo "ERROR: clock/TPS state not stable before $m; aborting."
    echo "Fix the GPU state, then re-run with TAG=$TAG (resume skips finished cells)."
    exit 2
  fi

  python3 -m scripts.run_benchmark \
    --config configs/config_locked.yaml \
    --phase both \
    --models "$m" \
    --out-dir "$OUT" \
    --log "$LOG" \
    $EXTRA_ARGS

  echo "[post] ${POST_SECONDS} s clock/TPS check"
  python3 scripts/clock_probe.py --model "$m" --seconds "$POST_SECONDS" $MEM_FLAG || {
    echo "ERROR: clock/TPS drifted after $m; aborting before the next model."
    exit 3
  }
done

echo "All models done: results/raw/$OUT"
echo "Next: ./scripts/finalize_locked.sh $TAG"

#!/usr/bin/env bash
# Derive metrics, run statistics/figures, and publish prefixed copies.
# Usage: ./scripts/finalize_locked.sh 10.31_locked_q8_clean
set -euo pipefail
cd "$(dirname "$0")/.."

TAG="${1:?usage: finalize_locked.sh <TAG>}"
OUT="results/raw/$TAG"
PROJECT_ROOT="$(cd ../../.. && pwd)"
RES="$PROJECT_ROOT/analysis/results"
FIG="$PROJECT_ROOT/analysis/figures"
mkdir -p "$RES" "$FIG"

echo "== 1/4 quality gate =="
python3 scripts/audit_locked.py --runs-dir "$OUT" --out-prefix "$TAG"

echo "== 2/4 derive metrics =="
python3 -m scripts.calculate_metrics --runs-dir "$OUT"

echo "== 3/4 statistics =="
python3 -m scripts.analyze_results --runs-dir "$OUT"

echo "== 4/4 figures =="
python3 -m scripts.visualize --runs-dir "$OUT"

echo "== publish prefixed copies =="
for f in all_runs.csv per_cell_summary.csv analysis.json text_and_perf_stats.json; do
  src="$OUT/derived/$f"
  [ -f "$src" ] && cp -f "$src" "$RES/${TAG}_${f}"
done
for f in figures/fig*; do
  [ -f "$f" ] || continue
  cp -f "$f" "$FIG/${TAG}_$(basename "$f")"
done

{
  echo "# Deliverable manifest — $TAG"
  echo
  echo "- generated: $(date -Iseconds)"
  echo "- dataset: \`$OUT\`"
  echo "- all_runs.csv md5: $(md5sum "$OUT/derived/all_runs.csv" | cut -d' ' -f1)"
  echo "- all_runs.csv rows: $(($(wc -l < "$OUT/derived/all_runs.csv") - 1))"
  echo
  echo "## Prefixed copies"
  echo
  ls -1 "$RES/${TAG}_"* 2>/dev/null | sed 's#^#- #'
  ls -1 "$FIG/${TAG}_"* 2>/dev/null | sed 's#^#- #'
} > "$RES/${TAG}_MANIFEST.md"

echo
echo "done. Prefixed outputs:"
echo "  $RES/${TAG}_*"
echo "  $FIG/${TAG}_*"
echo "Quality gate: $OUT/${TAG}_quality.md"

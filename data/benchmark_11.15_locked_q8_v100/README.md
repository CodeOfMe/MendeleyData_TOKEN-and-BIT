# Main benchmark — 11.15 locked-clock Q8 run

This directory is the main experiment of the deposit. See the top-level
`README.md` and `DATA_DICTIONARY.md` for the full description.

| Path | Contents |
|---|---|
| `A_fixed_tokens/` | 40,000 raw JSON cells (Experiment A: fixed token budget) |
| `B_fixed_semantic_length/` | 40,000 raw JSON cells (Experiment B: fixed semantic length) |
| `derived/all_runs.csv` | One analysis-ready row per cell (80,000 rows; 79,935 valid) |
| `derived/per_cell_summary.csv` | Mean/median/std/p5/p95/ci95 per experiment-model-language cell |
| `derived/analysis.json` | Rank correlations, variance decomposition, effect sizes |
| `derived/text_and_perf_stats.json` | Text and throughput distributions |
| `model_summary/` | Per-model rollups written by the orchestrator |
| `*_quality.md`, `*_clock_*`, `RUN_REPORT.md`, `run_meta.json` | Quality gate and run metadata |

Quick validation of the valid-run count:

```bash
python3 - <<'PY'
import csv
p = "derived/all_runs.csv"
rows = list(csv.DictReader(open(p, encoding="utf-8")))
valid = [r for r in rows if r["response_text_empty"] != "1"]
print(len(rows), "rows;", len(valid), "valid")
PY
```

Expected: `80000 rows; 79935 valid`.

Note: `run_meta.json` and `RUN_REPORT.md` describe only the last driver
invocation. The complete matrix is the union of the raw directories and is
summarized by `derived/all_runs.csv`.

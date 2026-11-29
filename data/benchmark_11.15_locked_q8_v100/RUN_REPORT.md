# Run report — results\raw\11.15_locked_q8_v100

- started:   2026-11-16T08:32:49.656706+00:00
- ended:     2026-11-16T09:23:02.951088+00:00
- elapsed_s: 3013.3
- phase:     both
- models:    1 (sorted by parameter_count_b asc)
- languages: 8 (incl. rus_Cyrl)
- samples:   200
- repeats:   5

## Per-model rollup

| experiment | model | cells | skipped | failed | retries | peak VRAM (MiB) | unload ok | unload (s) | initial load (ms) | errors |
|---|---|---:|---:|---:|---:|---:|:---:|---:|---:|---:|
| A_fixed_tokens | llama3.2:1b | 0 | 8000 | 0 | 0 | 1956 | ✓ | 0.2 | 7195 | 0 |
| B_fixed_semantic_length | llama3.2:1b | 4431 | 3569 | 0 | 1 | 2010 | ✓ | 0.7 | 6422 | 0 |

## Output layout

- Raw per-cell JSON: `<REPRO_ROOT>\code\benchmark\results\raw\11.15_locked_q8_v100/<experiment>/<model>__<lang>__<sample>__rNN.json`
- Per-model summaries: `<REPRO_ROOT>\code\benchmark\results\raw\11.15_locked_q8_v100/model_summary/<model>__<experiment>.json`
- This report: `<REPRO_ROOT>\code\benchmark\results\raw\11.15_locked_q8_v100/RUN_REPORT.md`

## How to analyse

```bash
python3 -m scripts.calculate_metrics --runs-dir <REPRO_ROOT>\code\benchmark\results\raw\11.15_locked_q8_v100
python3 -m scripts.analyze_results  --runs-dir <REPRO_ROOT>\code\benchmark\results\raw\11.15_locked_q8_v100
```

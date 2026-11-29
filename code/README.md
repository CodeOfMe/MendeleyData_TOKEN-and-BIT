# Code

Two independent, runnable code trees are included.

## `benchmark/`

The main multilingual benchmark. It was used to produce
`data/benchmark_11.15_locked_q8_v100/`.

```bash
cd benchmark
python3 -m scripts.calculate_metrics \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100
python3 -m scripts.analyze_results \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100
python3 -m scripts.visualize \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100
```

Key modules:

| Path | Role |
|---|---|
| `scripts/run_benchmark.py` | Main matrix runner: model lifecycle, resume, retries, per-cell telemetry |
| `scripts/model_orchestrator.py` | Load/unload, VRAM and clock checks |
| `scripts/host_telemetry.py` | `nvidia-smi` / `psutil` / `/proc` snapshots |
| `scripts/ollama_client.py` | Thin Ollama client |
| `scripts/calculate_metrics.py` | Raw JSON → `all_runs.csv` and per-cell summaries |
| `scripts/analyze_results.py` | Spearman/Kendall, variance decomposition, effect sizes |
| `scripts/visualize.py` | Figure generation |
| `scripts/audit_locked.py`, `audit_table1_bitperchar.py` | Quality/audit checks |
| `configs/config_locked.yaml` | Exact configuration of the deposited 11.15 run |
| `configs/config.yaml` | Development configuration |
| `datasets/build_dataset.py` | Rebuilds the FLORES-200 samples from the public source |
| `prompts/experiment_a.json`, `experiment_b.json` | Prompt templates |

The original project README is `benchmark/README.md`. It describes the
development workstation (RTX 4060); the deposited 11.15 run was executed on the
V100 workstation documented in `data/benchmark_11.15_locked_q8_v100/`. The
locked configuration is in `configs/config_locked.yaml`.

## `server_analysis/`

`paper_server_analysis.py` recomputes every server-side number in the paper
from `data/server_replication_2026-11-08/` and writes
`paper_numbers.json`, `paper_numbers.md`, `fig7.pdf` and `fig8.pdf`.

```bash
python3 server_analysis/paper_server_analysis.py
python3 server_analysis/paper_server_analysis.py --no-figures
```

The same script, plus the join and validation scripts, is also shipped inside
`data/server_replication_2026-11-08/` (`analysis/` and
`A_server_new_2026-11-08/scripts/`), so that folder remains self-contained.

## Requirements

Python 3.10+ is recommended (the deposited run used 3.13.9). Install:

```bash
python3 -m pip install -r requirements.txt
```

An Ollama daemon is required only for re-running the benchmark, not for
recomputing the metrics from the deposited raw JSON. The server-side analysis
uses only the files in the deposit.

# Token/s vs UTF-8 Bit/s: multilingual LLM throughput data and code

This deposit accompanies the manuscript **“Output Metrology: A Unified Frame of
Reference for Cross-Model, Cross-Lingual Generation Throughput.”** It contains
the controlled benchmark, the server-side replication, the derived statistics,
the publication figures, and the analysis code needed to reproduce the
reported numbers.

- **Version:** 1.0 (deposited 2026-11-25)
- **Data license:** CC BY 4.0, except the FLORES-200-derived prompt samples,
  which remain CC BY-SA 4.0 (see `LICENSE-DATA.md`)
- **Code license:** MIT (see `LICENSE-CODE.txt`)
- **Contact:** replace with the corresponding author before publishing

---

## 1. What the study measures

A token is defined by a model’s tokenizer, so **Token/s** counts tokenizer
units, not text. The deposit keeps Token/s and adds a tokenizer-independent
unit: the UTF-8 byte count of the generated string, from which the study
derives

```
Bit/s      = 8 · B / t
Bit/Token  = 8 · B / N_tok
```

where `B` is the UTF-8 byte length of the generated text, `N_tok` the number of
generated tokens, and `t` the generation time. The identity
`Bit/s = Token/s × Bit/Token` is used as a self-consistency check. The data
support rank comparisons between Token/s and Bit/s across models, languages and
tokenizer families.

## 2. Contents

```
.
├── README.md                     ← this file
├── README_zh.md                  ← Chinese quick guide
├── MENDELEY_METADATA.md          ← title, abstract and keywords for the web form
├── DATA_DICTIONARY.md            ← every file, column and JSON field
├── DESENSITIZATION_LOG.md        ← exactly what was redacted and how
├── CITATION.cff
├── LICENSE-DATA.md
├── LICENSE-CODE.txt
├── manifest_sha256.txt           ← checksums of every file in the deposit
├── data/
│   ├── benchmark_11.15_locked_q8_v100/   ← main experiment (Experiment A + B)
│   ├── server_replication_2026-11-08/    ← single-model MoE serving replication
│   ├── flores200_samples/                ← the 200 aligned FLORES-200 prompts
│   └── figures/                          ← publication figures (PDF/PNG)
├── code/
│   ├── benchmark/                ← benchmark runner, metrics, statistics, plots
│   └── server_analysis/          ← server-side paper-level recomputation
└── TOKEN-and-BIT_code.zip        ← the same code directory, zipped
```

### 2.1 Main benchmark (`data/benchmark_11.15_locked_q8_v100/`)

| Item | Value |
|---|---|
| Design | 5 models × 8 languages × 200 sentences × 5 repeats × 2 experiments |
| Raw cells | 80,000 JSON files (40,000 per experiment) |
| Valid generations | **79,935** (65 empty responses excluded) |
| Models | `granite4:350m-h`, `LiquidAI/lfm2.5-350m:latest`, `qwen3:0.6b-q8`, `qwen3.5:0.8b`, `llama3.2:1b` (all Q8_0) |
| Languages | English, Chinese, Japanese, Korean, Spanish, French, German, Russian |
| Prompts | 200 aligned FLORES-200 `devtest` sentences, seed 42 |
| Hardware | Tesla V100-SXM2-16GB (one card), Xeon E5-2699 v3, 64 GB RAM, Windows 11 |
| Runtime | Ollama 0.23.0, Python 3.13.9 |
| Clock control | SM 1530 MHz, memory 877 MHz, locked for the whole run |
| Decoding | temperature 0.0, top_p 1.0, top_k 1, seed 42, ctx 4096 |
| Experiment A | fixed token budget: `num_predict` 1024 (4096 for thinking models) |
| Experiment B | fixed semantic length: prompt asks for ≈256 characters; token count varies |
| Timestamp | 2026-11-16 (UTC+08:00) |

The raw directory contains one self-describing JSON per generation (prompt,
response, Ollama timings, host telemetry, client timing). The `derived/`
directory contains the analysis-ready tables; `model_summary/` contains the
per-model rollups; the `*_quality.md`, `*_clock_*`, `RUN_REPORT.md` and
`run_meta.json` files document the quality gate.

### 2.2 Server replication (`data/server_replication_2026-11-08/`)

An independent external-validity check on a 128B mixture-of-experts serving
stack, reported in the manuscript’s server-side section and appendix.

| Item | Value |
|---|---|
| Engine | Strata 0.1.47, `qwen3.8-flash-next-IQ2_XS` (~128B MoE, IQ2_XS, expert offload, speculative decoding) |
| Cell | `A_rerun_capped256_c1`: 256-token cap, concurrency 1, short context |
| Design | 8 rounds × 8 languages = 64 blocks; 50 sentences / 180 s per block |
| Requests | 2,695 sent; **2,690 valid** (3 timeouts, 2 HTTP 502); no empty responses |
| Server metrics | `/metrics` at 1 Hz, 5,935 rows |
| Hardware | Tesla V100-SXM2-16GB, Xeon E5-2699 v3, 64 GB RAM |
| Window | 2026-11-08 12:01–15:47 (Asia/Shanghai) |
| Validation | `analysis/validation.json` → `ok: true`, 64/64 blocks, 0 long requests, 0 throttle |

The folder includes the client-side per-request ledger, server `/metrics`
snapshots, 1 Hz hardware/power/KV monitor CSVs, joined analysis tables, logs,
and the exact configuration and validation scripts. See its `README.md`.

### 2.3 Prompt samples (`data/flores200_samples/`)

`samples.jsonl` contains the 200 selected FLORES-200 sentences in all eight
languages, with the original line number. `dataset_info.json` records the
selection seed, source, license and SHA-256. The full FLORES-200 corpus is not
redistributed; `code/benchmark/datasets/build_dataset.py` rebuilds the cache
from the public source.

### 2.4 Figures (`data/figures/`)

Publication-quality PDF/PNG figures generated from the derived tables and the
server-side data. The manuscript figure numbers are listed in the file names
where available.

## 3. Quick start

### 3.1 Recompute the main tables

```bash
cd code/benchmark
python3 -m scripts.calculate_metrics \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100
python3 -m scripts.analyze_results \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100
```

The derived CSV/JSON files are already included; these commands are for
verification. `--runs-dir` may also point at a fresh run directory.

### 3.2 Recompute the server-side numbers and figures

```bash
python3 code/server_analysis/paper_server_analysis.py            # numbers + fig7/fig8
python3 code/server_analysis/paper_server_analysis.py --no-figures
```

The script reads only `data/server_replication_2026-11-08/` and writes
`paper_numbers.json`, `paper_numbers.md` and the figures next to the server
data. The same script is also shipped inside
`data/server_replication_2026-11-08/analysis/` so the data folder is
self-contained.

### 3.3 Re-run the benchmark (optional)

The full matrix needs the exact hardware and a local Ollama daemon. The code
supports resume, model lifecycle management and per-cell telemetry:

```bash
cd code/benchmark
python3 -m datasets.build_dataset --config configs/config_locked.yaml
./scripts/start_benchmark.sh --config configs/config_locked.yaml
```

See `code/benchmark/README.md` for flags and the original hardware notes. The
`config_locked.yaml` reproduces the deposited 11.15 run; `config.yaml` is the
development configuration.

## 4. Reproducibility and quality gates

- **Fixed clock:** 877 MHz memory clock and 1530 MHz SM clock were verified for
  every cell; see `11.15_locked_q8_v100_clock_audit.csv` and `*_quality.md`.
- **No cross-experiment contamination:** Experiment A and B were run in
  separate phases per model; one model was resident at a time.
- **Warm-up:** one warm-up generation per model was discarded before the five
  measured repeats.
- **Empty outputs:** 65 empty responses (30 `granite4:350m-h`, 35
  `LiquidAI/lfm2.5-350m:latest`) are retained in `all_runs.csv` with
  `response_text_empty=1` but excluded from the 79,935 valid-run statistics.
- **Identity check:** `identity_err` in `all_runs.csv` is the absolute
  deviation of `Bit/s − Token/s × Bit/Token`; its maximum is ≈3.6×10⁻¹².
- **Server validation:** `validation.json` gates on block completeness, request
  counts, long requests, engine restarts and GPU temperature.

## 5. Desensitization

The public copy was produced from the private working copy by exact-string
replacement only. Windows user names, local absolute paths, the private
serving endpoint and the private project root were replaced with placeholders
such as `<WINDOWS_USER_PROFILE>`, `<OLLAMA_MODELS>`, `<PROJECT_ROOT>`,
`<HOME>` and `<SERVER_HOST>`. No API keys, passwords or personal names were
present in the data. The substitutions preserve JSON validity, CSV quoting and
all measured values. Full counts and the verification procedure are in
`DESENSITIZATION_LOG.md`.

## 6. Citation

If you use this deposit, please cite the manuscript and the dataset:

```text
Author(s). (2026). Replication Data for: Output Metrology: A Unified Frame of
Reference for Cross-Model, Cross-Lingual Generation Throughput [Data set].
Mendeley Data. https://doi.org/[DOI to be assigned]
```

`CITATION.cff` contains the same information in machine-readable form. Update
the author list and DOI before publishing the record.

## 7. License

- **Data and derived tables:** Creative Commons Attribution 4.0 International
  (CC BY 4.0).
- **FLORES-200-derived prompt samples:** CC BY-SA 4.0, inherited from
  FLORES-200. Attribution: Facebook AI Research, FLORES-200.
- **Code:** MIT License.

See `LICENSE-DATA.md` and `LICENSE-CODE.txt` for the full texts and the
attribution notice.

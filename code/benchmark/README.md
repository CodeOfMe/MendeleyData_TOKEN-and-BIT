# Token/s vs UTF-8 Bit/s — Cross-Model Multilingual Benchmark

This benchmark studies whether `Token/s` is a reliable cross-model / cross-tokenizer / cross-language
generation-throughput metric, or whether `UTF-8 Bit/s` (payload throughput) is more meaningful.

It strictly follows the specification in
`跨模型、跨语种生成吞吐率的 Token-s 与 Bit-s 对比研究.md`.

## Hardware / software reality

* GPU: NVIDIA RTX 4060 (8 GB VRAM)
* RAM: 15 GB
* Ollama: 0.23.0
* All models must be invoked through the local Ollama daemon (`http://localhost:11434`).

The large local models shipped in `/media/hope/EFD9-7006/models/`
(`GLM-4.7-Flash-Q4_K_M`, `Qwen3.5-35B-A3B-Q4_K_M`, `gpt-oss-20b`) exceed the 8 GB VRAM
ceiling and therefore cannot be benchmarked on this machine. The benchmark currently
runs on the smaller models already pulled into Ollama (`qwen3:0.6b`,
`llama3.2:1b`, `deepseek-r1:1.5b`, `qwen3-vl:2b`, `qwen3.5:0.8b`). When larger
quantizations or new models become available, just append them to
`configs/config.yaml`.

## Layout

```
benchmark/
├── configs/
│   └── config.yaml          # Single source of truth (models, langs, params)
├── datasets/
│   └── build_dataset.py     # Downloads FLORES-200, builds aligned samples
├── prompts/
│   ├── experiment_a.json    # Fixed-token experiment prompts
│   └── experiment_b.json    # Fixed-semantic-length experiment prompts
├── scripts/
│   ├── ollama_client.py     # Thin wrapper around ollama-python chat
│   ├── run_benchmark.py     # Main entry — runs the full matrix
│   ├── calculate_metrics.py # UTF-8 bytes/bits + derived metrics
│   ├── analyze_results.py   # Stats: Spearman, Kendall, ANOVA, effect sizes
│   ├── visualize.py         # Figure 1–7
│   └── report.py            # Final REPORT.md generator
├── results/
│   ├── raw/                 # One JSON per (model, language, prompt, run)
│   └── derived/             # CSV summary tables
└── figures/                 # PNG outputs of visualize.py
```

## Quick start

```bash
# 1. Build the dataset (downloads FLORES-200 once, caches locally)
python3 -m datasets.build_dataset --config configs/config.yaml

# 2. Launch the full benchmark in the background (RESUMES by default)
./scripts/start_benchmark.sh                 # full matrix, RESUME
./scripts/start_benchmark.sh --clean         # wipe results then start fresh
./scripts/start_benchmark.sh --no-resume     # run from scratch (overwrite)
./scripts/start_benchmark.sh --models qwen3:0.6b,lfm2.5-350m
./scripts/start_benchmark.sh --samples 3 --repeats 3

# 3. Pause and resume at any time
./scripts/stop_benchmark.sh          # SIGTERM (5s grace, then SIGKILL)
./scripts/start_benchmark.sh         # automatically picks up where it left off

# 4. Watch progress live
python3 -m scripts.watch_progress              # refresh every 2s
python3 -m scripts.watch_progress --interval 5
python3 -m scripts.watch_progress --once       # snapshot to stdout
python3 -m scripts.watch_progress --plain      # key=value (for grep/jq)
./scripts/start_benchmark.sh --status          # snapshot then exit (alias)

# 5. Inspect / debug
tail -F logs/run.log                 # raw streamed output
cat .run.pid                          # current PID

# 6. After benchmark finishes, run the analysis chain
python3 -m scripts.calculate_metrics
python3 -m scripts.analyze_results
python3 -m scripts.visualize
python3 -m scripts.report
```

## Resume semantics

`start_benchmark.sh` defaults to `--resume`. The runner:
  * **skips** any `(model, lang, sample, repeat)` tuple whose raw JSON already
    exists on disk
  * **does not** redo warm-up runs
  * **does not** delete any previous results

Use `--clean` to wipe `results/` first, or `--no-resume` / `--overwrite`
to force a full re-run.

## Metric definitions (md §7–10)

| Symbol                | Formula                                                 |
|-----------------------|---------------------------------------------------------|
| `Token/s`             | `eval_count / (eval_duration / 1e9)`                   |
| `UTF-8 Byte/s`        | `len(text.encode("utf-8")) / (eval_duration / 1e9)`     |
| `UTF-8 Bit/s`         | `8 * len(text.encode("utf-8")) / (eval_duration / 1e9)` |
| `Bytes/Token`         | `utf8_bytes / eval_count`                               |
| `Bits/Token`          | `8 * utf8_bytes / eval_count`                           |
| `Token/Char`          | `eval_count / char_count`                               |
| `Bytes/Char`          | `utf8_bytes / char_count`                               |
| `ExpansionRatio`      | `tokens_model / tokens_reference`                       |
| **Identity check**    | `Bit/s == Token/s * Bits/Token` (must always hold)      |

`eval_duration` is the **generation-only** time returned by Ollama.
`total_duration`, `load_duration`, `prompt_eval_duration` are stored separately
and **never** mixed into the throughput denominator.

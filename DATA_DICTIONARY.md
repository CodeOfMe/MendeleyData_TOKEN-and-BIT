# Data dictionary

All paths below are relative to the deposit root. Timestamps are UNIX epoch
seconds unless a column name says otherwise; wall-clock strings use ISO 8601.
UTF-8 is the encoding of every text file.

---

## 1. Main benchmark

Root: `data/benchmark_11.15_locked_q8_v100/`

### 1.1 File naming

Raw cells:

```
<experiment>/<model>__<language>__<sample>__r<repeat>.json
```

- `<experiment>`: `A_fixed_tokens` or `B_fixed_semantic_length`
- `<model>`: Ollama model name with `:` and `/` replaced by `_`
  (for example `granite4_350m-h`, `LiquidAI_lfm2.5-350m_latest`)
- `<language>`: FLORES-200 language code (`eng_Latn`, `zho_Hans`, …)
- `<sample>`: `s0000` … `s0199`
- `<repeat>`: `r00` … `r04`

Example: `A_fixed_tokens/granite4_350m-h__deu_Latn__s0000__r00.json`.

### 1.2 Raw cell JSON

One object per generation. The top-level keys are:

| Field | Type | Meaning |
|---|---|---|
| `experiment` | string | `A_fixed_tokens` or `B_fixed_semantic_length` |
| `model` | string | Ollama model tag used for the call |
| `language` | string | FLORES-200 language code |
| `sample_id` | string | `s0000`–`s0199` |
| `repeat` | int | Repeat index, 0–4 |
| `prompt` | object | `system`, `user`, `source_text` actually sent |
| `options` | object | `temperature`, `top_p`, `top_k`, `seed`, `num_ctx`, `num_predict` |
| `response_text` | string | Visible generated text (empty for the 65 excluded cells) |
| `ollama` | object | Ollama-reported durations and counts: `total_duration`, `load_duration`, `prompt_eval_duration`, `eval_duration`, `eval_count`, `prompt_eval_count`, `done_reason` (nanoseconds for durations) |
| `raw_response` | object | Unmodified Ollama response: `model`, `created_at`, `message.role`, `message.content`, `done`, `done_reason`, the same duration/count fields, and `prompt_eval_cached_count` when present |
| `host` | object | Host telemetry sampled immediately before (`pre_call`) and after (`post_call`) the request |
| `client` | object | Client-side timestamps and HTTP metadata for the request |
| `retry` | object | `attempt`, `max_attempts`, `wall_clock_request_unix` |
| `wall_clock_unix` | float | Client completion time (epoch seconds) |

`host.pre_call` and `host.post_call` each contain:

| Field | Meaning |
|---|---|
| `timestamp_unix` | Sample time |
| `nvidia_smi` | `gpus` list with `index`, `name`, `vram_used_mib`, `vram_total_mib`, `util_pct`, `mem_util_pct`, `power_w`, `temp_c`, `sm_clock_mhz`, `mem_clock_mhz`; plus `method` and `gpu_filter` |
| `psutil` | Process-tree snapshot: `ollama_pid`, `pid`, `cpu_pct`, `rss_mib`, `vms_mib`, `num_threads`, `status`, `nice`, `ctx_switches`, `tree_cpu_pct`, `tree_rss_mib`, `tree_threads`, `tree_process_count`, `children` (each with `pid`, `name`, `cmdline`, `rss_mib`, `status`) |
| `proc` | Linux `/proc` probe; on the Windows host it records `error: "/proc/<pid> does not exist"` |

`host.client` (inside `host`) contains:

| Field | Meaning |
|---|---|
| `request_sent_unix` | Request send time |
| `first_byte_unix` | First response byte |
| `response_received_unix` | Last response byte |
| `payload_received_unix` | Payload assembled |
| `total_wall_ms` | Wall time from send to last byte (ms) |
| `queue_wait_ms` | Time before the first byte, used as a queue/wait proxy (ms) |
| `http_status` | HTTP status code |
| `response_headers` | `Content-Type`, `Date`, `Content-Length`, `Connection` |
| `vram_delta_mib` | VRAM change across the call (MiB) |

> **Desensitization:** `cmdline` strings contained the Windows user profile and
> model paths. They are now `<WINDOWS_USER_PROFILE>` and `<OLLAMA_MODELS>`.
> No other field was changed.

### 1.3 `derived/all_runs.csv`

One row per raw cell (80,000 rows), including the 65 empty responses.

| Column | Unit | Definition |
|---|---|---|
| `experiment`, `model`, `language`, `sample_id`, `repeat` | — | Identifiers |
| `eval_count` | tokens | Generated tokens (`N_tok`) |
| `eval_duration_ns` | ns | Generation duration from Ollama |
| `eval_duration_s` | s | `eval_duration_ns / 1e9` (`t`) |
| `char_count` | characters | Unicode code points in `response_text` (`C`) |
| `utf8_bytes` | bytes | UTF-8 length of `response_text` (`B`) |
| `utf8_bits` | bits | `8 × B` |
| `token_per_second` | token/s | `N_tok / t` |
| `byte_per_second` | byte/s | `B / t` |
| `bit_per_second` | bit/s | `8 × B / t` |
| `bytes_per_token` | byte/token | `B / N_tok` |
| `bits_per_token` | bit/token | `8 × B / N_tok` |
| `token_per_char` | token/char | `N_tok / C` |
| `bytes_per_char` | byte/char | `B / C` |
| `identity_err` | absolute | `abs(bit_per_second − token_per_second × bits_per_token)`; should be ≤ 1e-9 |
| `response_text_empty` | 0/1 | 1 if `response_text` is empty (excluded from valid statistics) |
| `done_reason` | string | Ollama stop reason (`stop`, `length`, …) |
| `expansion_ratio` | ratio | `N_tok(model) / N_tok(granite4:350m-h)` for the same (experiment, language, sample, repeat) cell; the reference model is the first entry of the config’s model list |

`eval_duration` excludes prompt processing and model loading; it is the
generation-stage time base used for all throughput metrics.

### 1.4 `derived/per_cell_summary.csv`

One row per (`experiment`, `model`, `language`, `metric`) with `n`, `mean`,
`median`, `std`, `p5`, `p95`, `ci95`. Metrics are the base metrics above.
Empty responses are excluded.

### 1.5 `derived/text_and_perf_stats.json`

Nested JSON with text-level and performance distributions: word length
(per language and global), bits per token (per model, per language, global),
sentence length in characters and UTF-8 bytes (per language and global), and
per-language Token/s and Bit/s summaries. CJK “words” are counted per Unicode
character; this is recorded in the JSON so the distributions are not compared
across scripts without care.

### 1.6 `derived/analysis.json`

Machine-readable output of the statistical analysis: rank correlations
(Spearman/Kendall), variance decomposition, effect sizes and the tests cited in
the manuscript. Regenerate with `scripts/analyze_results.py`.

### 1.7 `model_summary/<model>__<experiment>.json`

Per-model rollup written by the orchestrator: `cells_attempted`,
`cells_saved`, `cells_failed`, `cells_skipped`, `retries`,
`warmups_attempted`, `warmups_failed`, `peak_vram_mib`,
`initial_load_duration_ns`, `unload_succeeded`, `unload_elapsed_s`, timestamps
and an error list.

### 1.8 Quality and run metadata

| File | Meaning |
|---|---|
| `run_meta.json` | Last driver invocation: out dir, start/end epoch and ISO, phase, models, languages, samples, repeats, retries, config path |
| `RUN_REPORT.md` | Human-readable per-model rollup for the last invocation |
| `11.15_locked_q8_v100_RUN_META.md` | Hardware, OS, clocks, decoding and warm-up protocol |
| `11.15_locked_q8_v100_quality.md` | Quality gate table: cells, clock modes, empty rate, truncation, duplicates, max gap |
| `11.15_locked_q8_v100_clock_setup.txt` | Exact `nvidia-smi` clock commands and settings |
| `11.15_locked_q8_v100_clock_audit.csv` | Per-model clock audit |

> The 11.15 batch was produced by several driver invocations (models were run
> in groups). `run_meta.json` and `RUN_REPORT.md` describe only the **last**
> invocation; the complete matrix is the union of the raw directories and is
> summarized in `derived/all_runs.csv` (80,000 rows). Do not infer the model
> list from `run_meta.json`.

---

## 2. FLORES-200 samples

Root: `data/flores200_samples/`

`samples.jsonl` has one object per selected sentence:

| Field | Meaning |
|---|---|
| `sample_id` | `s0000`–`s0199` |
| `flores_line_no` | 0-based line number in the FLORES-200 `devtest` split |
| `texts` | Object mapping each of the eight language codes to the aligned sentence |

`dataset_info.json` records the source URL, original release, license
(CC-BY-SA-4.0), the eight language codes, 1,012 available sentences, 200
selected, selection seed 42, and the file SHA-256 at build time.

The full 1,012-sentence cache is **not** included. Rebuild it with
`code/benchmark/datasets/build_dataset.py`.

---

## 3. Server replication

Root: `data/server_replication_2026-11-08/`

### 3.1 Top level

| Path | Contents |
|---|---|
| `README.md` | Experiment description, directory map, key numbers, quality notes |
| `SERVER_PAPER_CROSSCHECK_2026-11-08.md` | Full data-to-paper cross-check |
| `A_server_new_2026-11-08/` | The complete run (client ledger, server metrics, monitor, analysis, logs, scripts) |
| `token-bit/` | Monitor tooling and the same 1 Hz CSVs as `A_server_new.../server_monitor/` (hard links in the private copy; independent copies here) |
| `analysis/` | Paper-level recomputation (`paper_numbers.json`, `paper_numbers.md`, `paper_server_analysis.py`) |
| `figures/` | `fig7.pdf`, `fig8.pdf` copies |

### 3.2 `client_run/`

| File / directory | Contents |
|---|---|
| `timeline.csv` | One row per block: start/end, status, `n_ok`, timeouts, tokens, bytes |
| `timeline.md` | Human-readable version |
| `plan.json` | The 64-block plan |
| `config_used.json`, `run_meta.json` | Actual configuration and code/manifest hashes |
| `events.jsonl` | Per-request event stream (≈100 MB) |
| `markers.csv` | Phase markers |
| `blocks/<tag>/records.jsonl` | One complete JSON object per request (see below) |
| `blocks/_<tag>.config.json` | Per-block configuration snapshot |
| `warmup/` | 120 s warm-up ledger |
| `validation.json` | Acceptance gates and `ok` flag |

`records.jsonl` fields (one JSON per line):

| Field | Meaning |
|---|---|
| `run_id`, `cell`, `round`, `block_id`, `point` | Run/block identifiers |
| `lang`, `sentence_id`, `item_id`, `nonce`, `length`, `regime` | Item identifiers and design labels (`short`, `capped256`) |
| `phase` | `active` or `warmup` |
| `request_id` | Per-request UUID |
| `status`, `validity`, `invalid_reason`, `error`, `http_status` | Outcome and validity |
| `content_text`, `reasoning_text` | Visible content and reasoning trace |
| `payload_bytes`, `char_count`, `reasoning_bytes`, `reasoning_chars` | Length counters |
| `received_content_text`, `received_payload_bytes` | Post-stream reconstructed text and byte count |
| `content_events` | Streaming chunks: `epoch`, cumulative `bytes`, cumulative `chars` |
| `*_ms`, `*_s`, `*_tokens`, `tok_s`, `draft*` | Timing, token and speculative-decoding counters |
| `prompt_tokens`, `reused`, `cache_hit` fields | Prompt and cache accounting |

### 3.3 `server_metrics/`

- `metrics.jsonl`: one JSON object per second (5,935 rows) from the engine’s
  `/metrics` endpoint. Top-level: `schema_version`, `seq`, `ts`,
  `received_epoch`, `node_id`, `status`, `http_status`, `latency_ms`, `data`.
  `data` contains `engine`, `live`, `requests` (recent request buffer),
  `conversation_cache`, `totals`, `hardware`, `hardware_static`, `history`.
  The `requests` buffer is the source of the per-request recovery used in the
  manuscript (2,582 of 2,690 matched, 96.0%).
- `meta.json`: engine fingerprint, hardware static information, counts and the
  metrics URL (host replaced by `<SERVER_HOST>`).

### 3.4 `server_monitor/`

1 Hz CSVs from the hardware monitor:

| File | Columns / meaning |
|---|---|
| `hardware_1s_2026-11-08.csv` | GPU index/name, pstate, fan, temperature, SM/memory clocks, power, throttle flags, PCIe, utilization, memory |
| `power_1s_2026-11-08.csv` | Per-GPU power, CPU load, estimated CPU power, baseline, `machine_est_w` (GPU measured + CPU estimate + 45 W baseline; **not** wall power), GPU share |
| `kv_1s_2026-11-08.csv` | Engine live state/queue, KV residency, expert cache, conversation cache, cumulative requests, GPU/CPU snapshot |
| `requests_2026-11-08.csv` | 15 s probe requests: queue, TTFT, engine prefill/decode, tokens, hit rate, speculative-decoding counters, ITL summary |
| `summary_1m_2026-11-08.csv` | Per-minute aggregates of the probe and monitor series |
| `itl_hist_2026-11-08.csv` | Inter-token-latency histogram buckets |
| `itl_samples_2026-11-08.csv` | Individual ITL samples with token index and phase |

`ts` is the wall-clock timestamp (`YYYY-MM-DD HH:MM:SS`), `ms` its millisecond
component.

### 3.5 `analysis/`

| File | Contents |
|---|---|
| `block_summary.csv` / `.json` | Per-block aggregation of client ledger + `/metrics` |
| `validation.json` | 64-block completeness and cleanliness gates (`ok: true`) |
| `monitor_block_summary.csv` | Block-level join with the 1 Hz monitor |
| `monitor_language_summary.csv` | Per-language medians used in the paper table |
| `monitor_join_summary.json` | Coverage, cross-checks and old/new comparison |
| `MONITOR_JOIN_NEW_ONLY.md` | Full monitor-join report for this run |
| `tokenizer_crosscheck.py` | Tokenizer/BPE cross-check helper |
| `server_paper_crosscheck.py` | Data-to-paper cross-check (the legacy part is frozen) |

### 3.6 `logs/` and `scripts/`

`logs/` holds the run log, the preflight/run/analysis log and the read-only
watchdog stream. `scripts/` holds the exact configuration (`config_run.json`,
`config.blocks.strata.A.rerun.json`), the load generator and support modules,
the preflight/poller/watch scripts, the run/launch/validation scripts and the
code fingerprints in `run_meta.json`. The API key is read from the environment
variable `STRATA_API_KEY`; **no key is stored in the deposit**.

---

## 4. Units, rounding and conventions

- Throughput uses **generation time** (`eval_duration`) only, not wall time,
  prompt processing or model loading.
- `char_count` counts Unicode code points; no normalization is applied before
  UTF-8 encoding.
- `bits_per_token` is a property of the *generated output*, not the model’s
  vocabulary; it varies with script and output composition.
- Time units: `*_ns` nanoseconds, `*_ms` milliseconds, `*_s` seconds.
- `machine_est_w` is an estimate, not a wall-plug measurement; do not compare
  it with PSU-rated power.
- The 65 empty responses are retained for provenance but excluded from the
  79,935 valid-run statistics.

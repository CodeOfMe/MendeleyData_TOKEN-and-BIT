# Mendeley Data — title, description and keywords

This file is a copy-paste draft for the Mendeley Data web form. Replace the
author, affiliation and DOI fields when the record is created.

---

## Recommended title

**Replication Data for: Output Metrology: A Unified Frame of Reference for Cross-Model, Cross-Lingual Generation Throughput**

Why this form: Mendeley Data indexes “Replication Data for: …” records well,
and the title is identical to the manuscript title, so the link between paper
and dataset is unambiguous. Use the manuscript title exactly as it appears in
the journal.

### Alternative titles

1. **Token/s vs UTF-8 Bit/s: 79,935 multilingual LLM generations under locked clocks and a 2,690-request MoE serving replication**
   - More descriptive and searchable; good if you prefer a data-first title.
2. **TOKEN-and-BIT: Cross-model, cross-lingual LLM generation throughput benchmark (Token/s, UTF-8 Bit/s, Bit/Token)**
   - Short project-style title; puts the metric names in the title.

The rest of this file assumes the recommended title.

---

## Description (abstract for the data record)

> This dataset supports a study of output metrology for large language model
> (LLM) inference. It asks whether tokens per second (Token/s) is a reliable
> unit for comparing generation throughput across models, tokenizers and
> languages, and it provides a tokenizer-independent alternative based on the
> UTF-8 byte length of the generated text: UTF-8 bits per second (Bit/s) and
> bits per token (Bit/Token).
>
> The main experiment contains 80,000 generations from five Q8-quantized
> open-weight models (`granite4:350m-h`, `LiquidAI/lfm2.5-350m:latest`,
> `qwen3:0.6b-q8`, `qwen3.5:0.8b`, `llama3.2:1b`) on eight languages (English,
> Chinese, Japanese, Korean, Spanish, French, German, Russian). Each model was
> run on 200 aligned FLORES-200 sentences with five repeats under two designs:
> Experiment A fixes the token budget, and Experiment B asks for a fixed
> semantic length of about 256 characters. All runs used greedy decoding
> (temperature 0, top_p 1, top_k 1, seed 42) on a Tesla V100-SXM2-16GB with
> locked SM and memory clocks. After excluding 65 empty responses, 79,935
> generations are valid. Each raw record includes the prompt, response, Ollama
> timings, host telemetry and client-side timing; derived tables provide
> Token/s, Bit/s, Bit/Token, bytes per character and the identity-check error.
>
> A second, independent component replicates the question on a 128B
> mixture-of-experts serving stack (Strata 0.1.47, `qwen3.8-flash-next-IQ2_XS`,
> speculative decoding, 256-token cap, concurrency 1): 64 blocks, 2,695
> requests (2,690 valid), 1 Hz server `/metrics`, hardware/power/KV monitor
> CSVs, and the joined analysis tables.
>
> The deposit also contains the 200 aligned FLORES-200 prompt samples, the
> publication figures, the benchmark and analysis code, and checksums for every
> file. Personal identifiers, local absolute paths and the private serving
> endpoint were replaced by placeholders; measured values are unchanged.

Word count: ~290. Trim to ~200 words if the form requires a shorter abstract.

### Short description (≈120 words)

> Data and code for “Output Metrology: A Unified Frame of Reference for
> Cross-Model, Cross-Lingual Generation Throughput.” The main benchmark
> contains 80,000 generations (79,935 valid) from five Q8 models on eight
> languages, using 200 aligned FLORES-200 sentences, five repeats and two
> designs (fixed token budget vs fixed semantic length), under locked GPU
> clocks. A second component replicates the analysis on a 128B MoE serving
> stack with 2,690 valid requests and 1 Hz server telemetry. Raw records include
> prompts, outputs, timings and host counters; derived tables give Token/s,
> UTF-8 Bit/s, Bit/Token and related metrics. The deposit includes analysis
> code, figures, a data dictionary and SHA-256 checksums.

---

## Keywords

Token/s; UTF-8 Bit/s; bits per token; LLM inference; generation throughput;
multilingual benchmarking; tokenization fairness; tokenizer; FLORES-200;
Ollama; mixture-of-experts; speculative decoding; reproducibility; performance
metrology.

(Use 8–12 in the web form; the first eight are the most important.)

## Subject / category

- Primary: **Computer Science → Artificial Intelligence**
- Secondary: **Computer Science → Performance and Reliability** (or the
  closest available category)
- Resource type: **Dataset**
- Format: JSON, JSONL, CSV, Markdown, Python, PDF, PNG

## Related publication

- Title: *Output Metrology: A Unified Frame of Reference for Cross-Model,
  Cross-Lingual Generation Throughput*
- Journal: *Information Processing & Management* (submitted, 2026)
- DOI: to be assigned
- Relationship: this deposit is the replication package for the article

## Data availability statement (for the manuscript)

> The data, derived tables and analysis code supporting this study are openly
> available in Mendeley Data at https://doi.org/[DOI to be assigned]. The
> deposit contains the raw per-generation records, the derived metric tables,
> the server-side replication, the FLORES-200 prompt samples, the figures and
> the complete analysis code. A SHA-256 manifest is provided for integrity
> verification.

## Author / affiliation fields

Fill in before publishing:

```text
Author 1: [Given name] [Family name] — [ORCID] — [Affiliation]
Author 2: ...
Corresponding author: [Name] — [Email]
```

## Version and notes

- Version: **1.0**
- Deposit date: **2026-11-25**
- Changes: first public release; private paths, Windows user name and the
  private serving host replaced by placeholders; checksums recomputed.
- Recommended citation: see `CITATION.cff` and `README.md` §6.

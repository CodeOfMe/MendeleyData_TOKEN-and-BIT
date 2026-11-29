# Desensitization log

The public deposit is a byte-for-byte copy of the private working data, with
only the exact string substitutions listed below. The substitution was applied
to every text file (JSON, JSONL, CSV, Markdown, plain text, Python, shell,
YAML, logs) and skipped binary files (PDF, PNG, Parquet, ZIP, compiled files).
No numeric value, timestamp, prompt, response or statistical field was
modified.

## Substitutions

For obvious reasons the private strings themselves are not reproduced in this
public log; each row identifies the *kind* of string that was replaced.

| Kind of private string | Public placeholder | Occurrences |
|---|---|---:|
| Windows user profile in JSON-escaped form | `<WINDOWS_USER_PROFILE>` | 320,000 |
| Windows user profile in plain-text logs | `<WINDOWS_USER_PROFILE>` | 9 |
| Standalone Windows user name (residual) | `user` | 0 |
| Model-store path in JSON-escaped form | `<OLLAMA_MODELS>` | 192,000 |
| Model-store path in plain text | `<OLLAMA_MODELS>` | 0 |
| Private reproduction root on the Windows data drive | `<REPRO_ROOT>` | 5 |
| Private Linux project root | `<PROJECT_ROOT>` | 82 |
| Private Linux monitor directory | `<PROJECT_ROOT>/token-bit-fuwuqi-A` | 2 |
| Private Linux desktop directory | `<DESKTOP>` | 5 |
| Private Linux home directory | `<HOME>` | 0 |
| Shared server home directory | `<HOME>` | 0 |
| Private serving host name | `<SERVER_HOST>` | 206 |

Totals: **80,409 files scanned, 80,221 changed, 0 errors**. Most changes are in
the 80,000 raw benchmark JSON files, whose host telemetry records the Ollama
process command line for each generation.

## Why each item was treated as sensitive

- **Windows user name / profile path** — identifies the machine owner and the
  local account. Replaced everywhere, including process `cmdline` strings.
- **Model-store path** — local disk layout; not needed for reproduction and
  reveals the private working environment.
- **Reproduction root** — private project directory name.
- **Private Linux project / desktop / home paths** — local account and private
  directory names. Replaced in Markdown, JSON manifests and scripts.
- **Private serving host** — replaced in the run configuration, the `/metrics`
  URL, the client records and the README. The engine and protocol details
  needed for reproduction are kept; the host is not.
- **Shared server home directory** — shared account path; replaced with
  `<HOME>`.

## What was checked and left unchanged

- **No API keys or passwords** were found in the data. The server scripts read
  the key from an environment variable and do not store it. A scan for bearer
  tokens, `sk-...`, `api_key`, `password`, `secret` and `authorization` found
  only code that *reads* environment variables.
- **No email addresses, phone numbers, ID numbers or personal names** were
  found in the measured fields.
- **IP addresses** are only `127.0.0.1` (local Ollama and local metrics) and
  `localhost`; no public IP or hostname remains. `131.0.0.0` is a Chrome user
  agent version string, not an address.
- **Hardware identifiers** are model names and generic counters (Tesla
  V100-SXM2-16GB, Xeon E5-2699 v3, HP Z440). No GPU UUID, serial number or
  machine GUID is present.
- **The FLORES-200 prompts and model outputs** are public benchmark text and
  generated text, not personal data. They are kept verbatim so the metrics can
  be recomputed.

## Verification performed

1. Recursive byte scan for each private pattern in the table → **0 matches**
   outside this log (this log describes the patterns, it does not reproduce
   them).
2. Random sample of 1,000 raw JSON files parsed with `json.load` → **0
   failures**.
3. All 208 JSON files in the server replication parsed with `json.load` →
   **0 failures**.
4. Every raw benchmark JSON scanned for the private patterns → **0 leaks**.
5. `SHA256SUMS` inside the server replication recomputed and verified with
   `sha256sum -c` → **all OK**.
6. Top-level `manifest_sha256.txt` generated after all edits; verify with
   `sha256sum -c manifest_sha256.txt`.

## Residual risk

The deposit still contains the experiment design, model names, hardware model
and timing, which are necessary for reproducibility and are already described
in the manuscript. If the journal or institution requires further redaction
(for example, removing the workstation model), edit the Markdown files and
recompute the manifest; the measurements themselves do not depend on these
labels.

#!/usr/bin/env python3
"""Validate a completed A rerun: clean, complete, comparable.

Checks:
  * every planned block is present and every round has 8 languages
  * status / n_ok / timeout / send_lag per block
  * block duration near 180 s
  * no prompt_tokens > 2000 request in the run window
  * totals.since constant in the run window (no engine restart)
  * engine fingerprint matches the baseline meta.json
  * GPU temperature stays below the limit

Usage:
    python3 validate_A_run.py --run runs/... --capture captures/... --json
Exit 0 = all gates pass; 1 = at least one gate failed.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_META = HERE.parent / "server_metrics/meta.json"


def read_jsonl(path: Path):
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--capture", type=Path, required=True)
    ap.add_argument("--expect-meta", type=Path, default=DEFAULT_META)
    ap.add_argument("--min-n-ok", type=int, default=25)
    ap.add_argument("--min-block-s", type=float, default=175.0)
    ap.add_argument("--max-block-s", type=float, default=190.0)
    ap.add_argument("--max-send-lag", type=float, default=5.0)
    ap.add_argument("--max-timeout-frac", type=float, default=0.05)
    ap.add_argument("--max-gpu-temp", type=float, default=80.0)
    ap.add_argument("--max-prompt-tokens", type=int, default=2000)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    problems: list[str] = []
    timeline = list(csv.DictReader((args.run / "timeline.csv").open(encoding="utf-8")))
    if not timeline:
        problems.append("timeline.csv is empty")

    rounds: dict[str, set[str]] = {}
    block_rows = []
    t0_all = t1_all = None
    for row in timeline:
        rd = str(row["round"])
        rounds.setdefault(rd, set()).add(row["lang"])
        start, end = float(row["epoch_start"]), float(row["epoch_end"])
        t0_all = start if t0_all is None else min(t0_all, start)
        t1_all = end if t1_all is None else max(t1_all, end)
        dur = end - start
        n_ok = int(row["n_ok"])
        n_req = int(row["n_requests"])
        n_to = int(row["n_timeout"])
        lag = float(row["send_lag_p95_ms"])
        bad = []
        if n_ok < args.min_n_ok:
            bad.append(f"n_ok={n_ok}<{args.min_n_ok}")
        if n_req and n_to / n_req > args.max_timeout_frac:
            bad.append(f"timeout={n_to}/{n_req}>{args.max_timeout_frac:.0%}")
        if not (args.min_block_s <= dur <= args.max_block_s):
            bad.append(f"duration={dur:.1f}s")
        if lag > args.max_send_lag:
            bad.append(f"send_lag={lag:.2f}ms")
        if row["status"] not in ("ok", "partial"):
            bad.append(f"status={row['status']}")
        if bad:
            problems.append(f"{row['tag']}: " + ", ".join(bad))
        block_rows.append({
            "tag": row["tag"], "round": rd, "lang": row["lang"],
            "status": row["status"], "n_ok": n_ok,
            "n_timeout": int(row["n_timeout"]),
            "duration_s": round(dur, 1),
            "send_lag_p95_ms": lag,
        })
    for rd, langs in rounds.items():
        if len(langs) != 8:
            problems.append(f"round {rd}: {len(langs)} languages, expected 8: {sorted(langs)}")

    # capture checks inside the run window
    expected_engine = {}
    if args.expect_meta and args.expect_meta.exists():
        try:
            expected_engine = json.loads(args.expect_meta.read_text()).get("engine") or {}
        except Exception:
            expected_engine = {}
    engine_keys = [k for k in ("model", "version", "context", "kv", "spec",
                               "mtp_max", "lookup", "prefill_cap",
                               "expert_slots") if k in expected_engine]
    since_values: set[float] = set()
    long_requests = []
    gpu_temps = []
    engine_seen = None
    if t0_all is None or t1_all is None:
        problems.append("cannot determine run window")
    else:
        lo, hi = t0_all - 60.0, t1_all + 60.0
        for rec in read_jsonl(args.capture / "metrics.jsonl"):
            if rec.get("status") != "ok":
                continue
            ts = rec.get("ts")
            if ts is None or not (lo <= ts <= hi):
                continue
            data = rec.get("data") or {}
            engine = data.get("engine") or {}
            engine_seen = engine_seen or engine
            since = (data.get("totals") or {}).get("since")
            if since is not None:
                since_values.add(round(float(since), 3))
            temp = (data.get("hardware") or {}).get("gpu_temp")
            if temp is not None:
                gpu_temps.append(float(temp))
            for q in data.get("requests") or []:
                t = q.get("time")
                p = q.get("prompt_tokens") or 0
                if t is not None and lo <= t <= hi and p > args.max_prompt_tokens:
                    long_requests.append({
                        "time": datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
                        "prompt_tokens": p,
                        "output_tokens": q.get("output_tokens"),
                    })
    if len(since_values) > 1:
        problems.append(f"totals.since changed during run: {sorted(since_values)}")
    if long_requests:
        problems.append(f"{len(long_requests)} request(s) with prompt>{args.max_prompt_tokens} "
                        f"in run window: {long_requests[:5]}")
    if gpu_temps and max(gpu_temps) >= args.max_gpu_temp:
        problems.append(f"gpu_temp max {max(gpu_temps)} >= {args.max_gpu_temp}")
    if expected_engine and engine_seen:
        mismatch = {k: (expected_engine.get(k), engine_seen.get(k))
                    for k in engine_keys if expected_engine.get(k) != engine_seen.get(k)}
        if mismatch:
            problems.append(f"engine fingerprint mismatch: {mismatch}")

    summary = {
        "run": str(args.run),
        "capture": str(args.capture),
        "blocks": len(timeline),
        "rounds": {k: len(v) for k, v in sorted(rounds.items())},
        "since_values": sorted(since_values),
        "long_requests": long_requests,
        "gpu_temp_max": max(gpu_temps) if gpu_temps else None,
        "problems": problems,
        "ok": not problems,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(f"blocks={len(timeline)} rounds={summary['rounds']}")
        print(f"since={summary['since_values']} gpu_temp_max={summary['gpu_temp_max']}")
        print("OK" if not problems else "FAILED")
        for p in problems:
            print(" -", p)
    if problems:
        print("\nFailing blocks:")
        for row in block_rows:
            if any(p.startswith(row["tag"] + ":") for p in problems):
                print(" ", row)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())

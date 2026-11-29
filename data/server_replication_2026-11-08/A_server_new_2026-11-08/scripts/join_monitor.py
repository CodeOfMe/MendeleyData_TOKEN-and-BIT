#!/usr/bin/env python3
"""Join the new A run with the server-side token-bit monitor CSVs.

Inputs (relative to this dataset folder)
  client run:     client_run/                        (timeline.csv + blocks/)
  server capture: server_metrics/                    (/metrics JSONL)
  monitor:        server_monitor/*.csv
  capture stats:  client_run/analysis/block_summary.csv

Outputs
  monitor_block_summary.csv
  monitor_language_summary.csv
  monitor_join_summary.json

Usage:
    python3 join_monitor.py
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics as st
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def epoch(ts: str, ms: str | None) -> float:
    value = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").timestamp()
    if ms:
        try:
            value += float(ms) / 1000.0
        except ValueError:
            pass
    return value


def numbers(rows: list[dict], key: str) -> list[float]:
    out = []
    for r in rows:
        v = r.get(key)
        if v in (None, "", "None"):
            continue
        try:
            out.append(float(v))
        except ValueError:
            pass
    return out


def mean(rows: list[dict], key: str):
    v = numbers(rows, key)
    return st.mean(v) if v else None


def median(rows: list[dict], key: str):
    v = numbers(rows, key)
    return st.median(v) if v else None


def p95(rows: list[dict], key: str):
    v = sorted(numbers(rows, key))
    if not v:
        return None
    return v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]


def maxv(rows: list[dict], key: str):
    v = numbers(rows, key)
    return max(v) if v else None


def minv(rows: list[dict], key: str):
    v = numbers(rows, key)
    return min(v) if v else None


def load_monitor(path: Path, day: str):
    hw = [r for r in read_csv(path / f"hardware_1s_{day}.csv")
          if r.get("gpu_index") == "1"]
    power = read_csv(path / f"power_1s_{day}.csv")
    kv = read_csv(path / f"kv_1s_{day}.csv")
    req = read_csv(path / f"requests_{day}.csv")
    for r in hw:
        r["_epoch"] = epoch(r["ts"], r.get("ms"))
    for r in power:
        r["_epoch"] = epoch(r["ts"], r.get("ms"))
    for r in kv:
        r["_epoch"] = epoch(r["ts"], r.get("ms"))
    for r in req:
        r["_epoch"] = epoch(r["ts_start"], r.get("ms_start"))
    return hw, power, kv, req


def window(rows: list[dict], lo: float, hi: float):
    return [r for r in rows if lo <= r["_epoch"] <= hi]


def block_monitor(row: dict, hw, power, kv, req, trim: float = 20.0):
    start, end = float(row["epoch_start"]), float(row["epoch_end"])
    lo, hi = start + trim, end - trim
    h = window(hw, lo, hi)
    p = window(power, lo, hi)
    k = window(kv, lo, hi)
    q = window(req, lo, hi)
    states = Counter(r.get("live_state") or "-" for r in k)
    power_mean = mean(h, "power_w")
    machine_mean = mean(p, "machine_est_w")
    block_s = end - start
    block_bytes = float(row.get("bytes") or 0)
    block_tokens = float(row.get("tokens") or 0)
    monitor_j_per_MB = (power_mean * block_s / (block_bytes / 1e6)
                        if power_mean is not None and block_bytes > 0 else None)
    monitor_machine_j_per_MB = (machine_mean * block_s / (block_bytes / 1e6)
                                if machine_mean is not None and block_bytes > 0 else None)
    monitor_j_per_1k_out = (power_mean * block_s / (block_tokens / 1000.0)
                            if power_mean is not None and block_tokens > 0 else None)
    req0 = numbers(k, "requests_total")
    prompt0 = numbers(k, "prompt_tokens_total")
    out = {
        "seq": int(row["seq"]),
        "round": int(row["round"]),
        "lang": row["lang"],
        "tag": row["tag"],
        "status": row["status"],
        "n_ok": int(row["n_ok"]),
        "n_timeout": int(row["n_timeout"]),
        "block_s": round(block_s, 1),
        "trim_s": trim,
        "block_bytes": block_bytes,
        "block_tokens": block_tokens,
        "monitor_j_per_MB": monitor_j_per_MB,
        "monitor_machine_j_per_MB": monitor_machine_j_per_MB,
        "monitor_j_per_1k_out": monitor_j_per_1k_out,
        "monitor_hw_n": len(h),
        "monitor_power_n": len(p),
        "monitor_kv_n": len(k),
        "probe_n": len(q),
        "hw_util_mean": mean(h, "util_gpu_pct"),
        "hw_power_mean_w": mean(h, "power_w"),
        "hw_power_p95_w": p95(h, "power_w"),
        "hw_power_max_w": maxv(h, "power_w"),
        "hw_temp_mean_c": mean(h, "temp_c"),
        "hw_temp_max_c": maxv(h, "temp_c"),
        "hw_sm_mean_mhz": mean(h, "sm_clock_mhz"),
        "hw_throttle_s": sum(1 for r in h if r.get("throttle_active") == "1"),
        "hw_pcie_gen": h[0].get("pcie_gen") if h else None,
        "hw_pcie_width": h[0].get("pcie_width") if h else None,
        "machine_est_mean_w": mean(p, "machine_est_w"),
        "machine_est_p95_w": p95(p, "machine_est_w"),
        "gpu1_power_mean_w": mean(p, "gpu1_power_w"),
        "cpu_load_mean_pct": mean(p, "cpu_load_pct"),
        "cpu_est_mean_w": mean(p, "cpu_est_w"),
        "kv_metrics_age_mean_s": mean(k, "metrics_age_s"),
        "kv_metrics_age_max_s": maxv(k, "metrics_age_s"),
        "kv_queued_max": maxv(k, "live_queued"),
        "kv_queued_mean": mean(k, "live_queued"),
        "kv_state_idle": states.get("idle", 0),
        "kv_state_reading": states.get("reading", 0),
        "kv_state_generating": states.get("generating", 0),
        "kv_requests_delta": (max(req0) - min(req0)) if req0 else None,
        "kv_prompt_tokens_delta": (max(prompt0) - min(prompt0)) if prompt0 else None,
        "probe_queue_p50_ms": median(q, "queue_ms"),
        "probe_queue_p95_ms": p95(q, "queue_ms"),
        "probe_ttft_p50_ms": median(q, "ttft_ms"),
        "probe_ttft_p95_ms": p95(q, "ttft_ms"),
        "probe_itl_p50_ms": median(q, "engine_itl_mean_ms"),
        "probe_itl_p95_ms": p95(q, "engine_itl_mean_ms"),
        "probe_decode_tok_s": median(q, "decode_tok_s"),
        "probe_prompt_tokens": median(q, "prompt_tokens"),
    }
    return out


def summarize_blocks(blocks: list[dict], capture_rows: list[dict]):
    cap = {r["tag"]: r for r in capture_rows}
    out = []
    for b in blocks:
        c = cap.get(b["tag"], {})
        row = dict(b)
        for k in ("n_matched", "prompt_tokens_med", "completion_tokens_med", "bpt_med",
                  "server_s_per_request", "server_s_per_1k_out", "server_s_per_MB",
                  "server_s_per_MB", "gpu_j_per_MB", "gpu_util_mean",
                  "gpu_power_mean_w", "gpu_temp_mean_c", "queue_max"):
            if k in c:
                row[f"cap_{k}"] = c[k]
        out.append(row)
    return out


def per_language(rows: list[dict]):
    by = {}
    for r in rows:
        by.setdefault(r["lang"], []).append(r)
    fields = [
        ("blocks", lambda rs: len(rs)),
        ("n_ok_med", lambda rs: st.median([r["n_ok"] for r in rs])),
        ("s_per_MB", lambda rs: st.median([float(r["cap_server_s_per_MB"])
                                          for r in rs if r.get("cap_server_s_per_MB") not in (None, "", "None")])),
        ("bpt", lambda rs: st.median([float(r["cap_bpt_med"])
                                     for r in rs if r.get("cap_bpt_med") not in (None, "", "None")])),
        ("kJ_per_MB", lambda rs: st.median([float(r["cap_gpu_j_per_MB"]) / 1000.0
                                           for r in rs if r.get("cap_gpu_j_per_MB") not in (None, "", "None")])),
        ("mon_kJ_per_MB", lambda rs: st.median([r["monitor_j_per_MB"] / 1000.0
                                               for r in rs if r["monitor_j_per_MB"] is not None])),
        ("mon_machine_kJ_per_MB", lambda rs: st.median([r["monitor_machine_j_per_MB"] / 1000.0
                                                       for r in rs if r["monitor_machine_j_per_MB"] is not None])),
        ("util", lambda rs: st.median([r["hw_util_mean"] for r in rs if r["hw_util_mean"] is not None])),
        ("power_W", lambda rs: st.median([r["hw_power_mean_w"] for r in rs if r["hw_power_mean_w"] is not None])),
        ("machine_W", lambda rs: st.median([r["machine_est_mean_w"] for r in rs if r["machine_est_mean_w"] is not None])),
        ("cpu_pct", lambda rs: st.median([r["cpu_load_mean_pct"] for r in rs if r["cpu_load_mean_pct"] is not None])),
        ("probe_q95_ms", lambda rs: st.median([r["probe_queue_p95_ms"] for r in rs if r["probe_queue_p95_ms"] is not None])),
        ("probe_itl_p50_ms", lambda rs: st.median([r["probe_itl_p50_ms"] for r in rs if r["probe_itl_p50_ms"] is not None])),
        ("kv_age_s", lambda rs: st.median([r["kv_metrics_age_mean_s"] for r in rs if r["kv_metrics_age_mean_s"] is not None])),
        ("throttle_s", lambda rs: sum(r["hw_throttle_s"] for r in rs)),
    ]
    out = []
    for lang in sorted(by):
        rs = by[lang]
        row = {"lang": lang, "blocks": len(rs)}
        for name, fn in fields[1:]:
            try:
                row[name] = fn(rs)
            except st.StatisticsError:
                row[name] = None
        out.append(row)
    return out


def spearman(a: list[float], b: list[float]):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    a, b = zip(*pairs)
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0] * len(v)
        for pos, i in enumerate(order):
            r[i] = pos + 1
        return r
    ra, rb = rank(a), rank(b)
    n = len(ra); ma = sum(ra) / n; mb = sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return cov / (va * vb) if va and vb else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, default=BASE / "client_run")
    ap.add_argument("--monitor", type=Path, default=BASE / "server_monitor")
    ap.add_argument("--out", type=Path, default=BASE / "analysis")
    ap.add_argument("--monitor-day", default="2026-11-08")
    ap.add_argument("--trim", type=float, default=20.0)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    timeline = read_csv(args.run / "timeline.csv")
    capture = read_csv(args.run / "analysis/block_summary.csv")
    hw, power, kv, req = load_monitor(args.monitor, args.monitor_day)

    blocks = [block_monitor(r, hw, power, kv, req, args.trim) for r in timeline]
    joined = summarize_blocks(blocks, capture)
    fields = list(joined[0].keys())
    with (args.out / "monitor_block_summary.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader(); w.writerows(joined)

    lang_rows = per_language(joined)
    with (args.out / "monitor_language_summary.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(lang_rows[0].keys()))
        w.writeheader(); w.writerows(lang_rows)

    # cross-check capture vs monitor hardware
    pairs_util = [(float(r["cap_gpu_util_mean"]), r["hw_util_mean"]) for r in joined
                  if r.get("cap_gpu_util_mean") not in (None, "", "None")
                  and r["hw_util_mean"] is not None]
    pairs_pow = [(float(r["cap_gpu_power_mean_w"]), r["hw_power_mean_w"]) for r in joined
                 if r.get("cap_gpu_power_mean_w") not in (None, "", "None")
                 and r["hw_power_mean_w"] is not None]
    cap_util = [x for x, _ in pairs_util]
    mon_util = [y for _, y in pairs_util]
    cap_pow = [x for x, _ in pairs_pow]
    mon_pow = [y for _, y in pairs_pow]
    summary = {
        "blocks": len(joined),
        "monitor_hw_rows": len(hw),
        "monitor_power_rows": len(power),
        "monitor_kv_rows": len(kv),
        "probe_rows": len(req),
        "monitor_samples_per_block": {
            "min": minv(joined, "monitor_hw_n"),
            "median": st.median([r["monitor_hw_n"] for r in joined]),
            "max": maxv(joined, "monitor_hw_n"),
        },
        "probe_per_block": {
            "min": minv(joined, "probe_n"),
            "median": st.median([r["probe_n"] for r in joined]),
            "max": maxv(joined, "probe_n"),
        },
        "kv_metrics_age_max_s": maxv(joined, "kv_metrics_age_max_s"),
        "throttle_s_total": sum(r["hw_throttle_s"] for r in joined),
        "crosscheck_spearman": {
            "util": spearman(cap_util, mon_util),
            "power": spearman(cap_pow, mon_pow),
        },
        "cap_util_mean": st.mean(cap_util) if cap_util else None,
        "mon_util_mean": st.mean(mon_util) if mon_util else None,
        "cap_power_mean": st.mean(cap_pow) if cap_pow else None,
        "mon_power_mean": st.mean(mon_pow) if mon_pow else None,
        "language": lang_rows,
    }


    (args.out / "monitor_join_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"blocks={len(joined)}  monitor hw rows={len(hw)}  probe rows={len(req)}")
    print(f"samples/block min/median/max: {summary['monitor_samples_per_block']}")
    print(f"probe/block min/median/max: {summary['probe_per_block']}")
    print(f"kv_metrics_age max: {summary['kv_metrics_age_max_s']} s")
    print(f"throttle samples: {summary['throttle_s_total']}")
    print(f"capture vs monitor util mean: {summary['cap_util_mean']:.1f} vs {summary['mon_util_mean']:.1f}  "
          f"rho={summary['crosscheck_spearman']['util']:.3f}")
    print(f"capture vs monitor power mean: {summary['cap_power_mean']:.1f} vs {summary['mon_power_mean']:.1f}  "
          f"rho={summary['crosscheck_spearman']['power']:.3f}")
    print("\nlang      blocks  s/MB    BPT  cap_kJ  mon_kJ  mach_kJ  util  W   machine  cpu%  probe_q95  itl50  kv_age  thr")
    for r in lang_rows:
        print(f"{r['lang']:9} {r['blocks']:>3} "
              f"{r['s_per_MB'] or 0:8.1f} {r['bpt'] or 0:5.2f} {r['kJ_per_MB'] or 0:7.1f} "
              f"{r['mon_kJ_per_MB'] or 0:7.1f} {r['mon_machine_kJ_per_MB'] or 0:8.1f} "
              f"{r['util'] or 0:5.0f} {r['power_W'] or 0:4.0f} {r['machine_W'] or 0:7.0f} "
              f"{r['cpu_pct'] or 0:4.0f} {r['probe_q95_ms'] or 0:8.1f} {r['probe_itl_p50_ms'] or 0:5.1f} "
              f"{r['kv_age_s'] or 0:6.2f} {r['throttle_s']:>4}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

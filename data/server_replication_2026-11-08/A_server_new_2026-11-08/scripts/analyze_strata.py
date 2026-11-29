#!/usr/bin/env python3
"""Merge the client ledger with the Strata /metrics snapshots.

The server endpoint returns a rolling request ring rather than Prometheus
counters.  Polling it repeatedly lets us reconstruct a per-request server
ledger by de-duplicating on the server start epoch.  Client records are then
matched to server records by (prompt_tokens, completion_tokens) and time
proximity; a late match (> --late-threshold seconds) is recorded as a
transport stall, not as server compute.

This is a first-pass analysis: block-level descriptive statistics, server
totals deltas, hardware means, energy integrals and the normalized cost
columns.  Inferential statistics live in a later step.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from pathlib import Path


def read_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - pos) + ordered[hi] * (pos - lo)


def median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def energy_j(samples):
    """Trapezoidal integration of gpu_power over client receive timestamps."""
    points = [(s["ts"], s["data"]["hardware"].get("gpu_power"))
              for s in samples
              if s.get("status") == "ok" and isinstance(s.get("data"), dict)
              and isinstance(s["data"].get("hardware"), dict)
              and s["data"]["hardware"].get("gpu_power") is not None]
    points = [(t, p) for t, p in points if p is not None]
    if len(points) < 2:
        return None
    total = 0.0
    for (t0, p0), (t1, p1) in zip(points, points[1:]):
        total += (p0 + p1) / 2.0 * (t1 - t0)
    return total


def server_ledger(capture: Path):
    """Every distinct request ever seen in any snapshot, keyed by server start."""
    ledger = {}
    for snap in read_jsonl(capture / "metrics.jsonl"):
        if snap.get("status") != "ok":
            continue
        data = snap.get("data") or {}
        for req in data.get("requests") or []:
            t = req.get("time")
            if t is None:
                continue
            # Later snapshots carry the completed record; keep the latest.
            ledger[t] = req
    return ledger


def match_client_to_server(client, ledger, used, late_threshold):
    """Greedy nearest-time match, requiring token counts to agree."""
    pt = (client.get("usage") or {}).get("prompt_tokens")
    ct = (client.get("usage") or {}).get("completion_tokens")
    send = client.get("epoch_send")
    if send is None:
        return None, None
    best = None
    best_delta = None
    for t, req in ledger.items():
        if t in used:
            continue
        if req.get("prompt_tokens") != pt or req.get("output_tokens") != ct:
            continue
        delta = t - send
        if -2.0 <= delta <= 300.0 and (best_delta is None or abs(delta) < abs(best_delta)):
            best, best_delta = (t, req), delta
    if best is None:
        return None, None
    used.add(best[0])
    return best[1], best_delta


def block_rows(run: Path, capture: Path, trim: float, late_threshold: float):
    timeline = list(csv.DictReader((run / "timeline.csv").open(encoding="utf-8")))
    ledger = server_ledger(capture)
    snapshots = [s for s in read_jsonl(capture / "metrics.jsonl")
                 if s.get("status") == "ok" and isinstance(s.get("data"), dict)]
    used = set()
    client_records = []
    for block in timeline:
        for rec in read_jsonl(run / "blocks" / block["tag"] / "records.jsonl"):
            rec["_block"] = block
            client_records.append(rec)
    client_records.sort(key=lambda r: r.get("epoch_send") or 0)

    matches = {}
    for rec in client_records:
        srv, delta = match_client_to_server(rec, ledger, used, late_threshold)
        matches[id(rec)] = (srv, delta)

    rows = []
    for block in timeline:
        start, end = float(block["epoch_start"]), float(block["epoch_end"])
        lo, hi = start + trim, end - trim
        recs = [r for r in client_records if r["_block"]["tag"] == block["tag"]]
        valid = [r for r in recs if r.get("status") == "ok"]
        matched = []
        late = []
        for r in valid:
            srv, delta = matches[id(r)]
            if srv is None:
                continue
            matched.append((r, srv, delta))
            if delta is not None and delta > late_threshold:
                late.append((r, srv, delta))

        window = [s for s in snapshots if lo <= s["ts"] <= hi]
        active = []
        for s in window:
            live = (s["data"].get("live") or {})
            if live.get("state") not in (None, "idle"):
                active.append(s)
        hardware = [s["data"].get("hardware") or {} for s in window]
        hw_active = [s["data"].get("hardware") or {} for s in active]

        # Cumulative totals deltas: use the nearest snapshots bracketing the
        # trimmed window.  Background traffic is visible as a positive residual.
        before = [s for s in snapshots if s["ts"] <= lo]
        after = [s for s in snapshots if s["ts"] >= hi]
        t0 = (before[-1]["data"].get("totals") if before else None) or {}
        t1 = (after[0]["data"].get("totals") if after else None) or {}
        totals = {}
        for key in ("requests", "prompt_tokens", "reused", "output_tokens",
                    "prompt_ms", "decode_ms"):
            if key in t0 and key in t1:
                totals[key] = t1[key] - t0[key]

        server_ms = sum((s["prompt_ms"] + s["decode_ms"]) for _, s, _ in matched) / 1000.0
        out_tokens = sum(s["output_tokens"] for _, s, _ in matched)
        visible_bytes = sum(r.get("payload_bytes") or 0 for r, _, _ in matched)
        n = len(matched)
        energy = energy_j(window)
        energy_active = energy_j(active) if len(active) >= 2 else None

        def stat(items, key, fn=mean):
            return fn([item.get(key) for item in items])

        rows.append({
            "seq": block["seq"],
            "cell": block["cell"],
            "round": block["round"],
            "lang": block["lang"],
            "tag": block["tag"],
            "n_client": len(recs),
            "n_valid": len(valid),
            "n_matched": n,
            "n_unmatched": len(valid) - n,
            "n_transport_late": len(late),
            "late_max_s": round(max((d for _, _, d in late), default=0.0), 2),
            "server_requests_delta": totals.get("requests"),
            "server_prompt_tokens_delta": totals.get("prompt_tokens"),
            "server_output_tokens_delta": totals.get("output_tokens"),
            "server_reused_delta": totals.get("reused"),
            "server_prompt_ms_delta": totals.get("prompt_ms"),
            "server_decode_ms_delta": totals.get("decode_ms"),
            "prompt_tokens_med": median([r.get("prompt_tokens") for r in valid]),
            "completion_tokens_med": median([r.get("completion_tokens_total") for r in valid]),
            "visible_bytes_med": median([r.get("payload_bytes") for r in valid]),
            "reasoning_bytes_med": median([r.get("reasoning_bytes") for r in valid]),
            "bpt_med": median([(r.get("payload_bytes") or 0) / r["completion_tokens_total"]
                               for r in valid if r.get("completion_tokens_total")]),
            "ttft_p50_ms": pct([r.get("ttft_ms") for r in valid], 0.5),
            "ttft_p95_ms": pct([r.get("ttft_ms") for r in valid], 0.95),
            "e2e_p50_ms": pct([r.get("e2e_ms") for r in valid], 0.5),
            "client_tokens_per_s": (sum(r.get("completion_tokens_total") or 0
                                         for r, _, _ in matched)
                                    / (sum(r.get("e2e_ms") or 0 for r, _, _ in matched) / 1000.0)
                                    if matched and sum(r.get("e2e_ms") or 0
                                                       for r, _, _ in matched) else None),
            "server_s_per_request": server_ms / n if n else None,
            "server_s_per_1k_out": server_ms / (out_tokens / 1000.0) if out_tokens else None,
            "server_s_per_MB": server_ms / (visible_bytes / 1e6) if visible_bytes else None,
            "server_ms_per_MB": 1000.0 * server_ms / (visible_bytes / 1e6) if visible_bytes else None,
            "server_decode_tok_s": (out_tokens / (sum(s["decode_ms"] for _, s, _ in matched) / 1000.0)
                                    if matched and sum(s["decode_ms"] for _, s, _ in matched) else None),
            "gpu_j_per_request": energy / n if energy and n else None,
            "gpu_j_per_MB": energy / (visible_bytes / 1e6) if energy and visible_bytes else None,
            "gpu_kj_per_MB": energy / (visible_bytes / 1e3) if energy and visible_bytes else None,
            "background_requests": ((totals.get("requests") - n)
                                    if totals.get("requests") is not None else None),
            "contaminated": (totals.get("requests") is not None and totals.get("requests") - n > 0),
            "gpu_util_mean": stat(hardware, "gpu_util"),
            "gpu_util_p95": pct([h.get("gpu_util") for h in hardware], 0.95),
            "gpu_power_mean_w": stat(hardware, "gpu_power"),
            "gpu_power_p95_w": pct([h.get("gpu_power") for h in hardware], 0.95),
            "gpu_temp_mean_c": stat(hardware, "gpu_temp"),
            "gpu_mem_used_mib": (max((h.get("gpu_mem_used") or 0) for h in hardware) / 2**20
                                 if hardware else None),
            "cpu_mean_pct": stat(hardware, "cpu"),
            "ram_used_gib": (stat(hardware, "ram_used") / 2**30 if hardware else None),
            "active_samples": len(active),
            "window_samples": len(window),
            "gpu_util_active_mean": stat(hw_active, "gpu_util"),
            "gpu_power_active_mean_w": stat(hw_active, "gpu_power"),
            "gpu_j_active": energy_active,
            "queue_max": max((s["data"].get("live") or {}).get("queued") or 0
                             for s in window) if window else None,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, type=Path)
    ap.add_argument("--capture", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--trim", type=float, default=20.0)
    ap.add_argument("--late-threshold", type=float, default=10.0)
    args = ap.parse_args()
    rows = block_rows(args.run, args.capture, args.trim, args.late_threshold)
    args.out.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    with (args.out / "block_summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    (args.out / "block_summary.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{'lang':10} {'n':>3} {'late':>4} {'srv_req':>7} {'out':>5} "
          f"{'ttft_p50':>8} {'srv_s/req':>9} {'s/MB':>7} {'util':>5} {'W':>6} {'J/MB':>7}")
    for r in rows:
        def fmt(v, d=2):
            return "-" if v is None else f"{v:.{d}f}"
        print(f"{r['lang']:10} {r['n_matched']:3d} {r['n_transport_late']:4d} "
              f"{str(r['server_requests_delta']):>7} {str(r['completion_tokens_med']):>5} "
              f"{fmt((r['ttft_p50_ms'] or 0)/1000, 1):>8} {fmt(r['server_s_per_request'], 3):>9} "
              f"{fmt(r['server_s_per_MB'], 4):>7} {fmt(r['gpu_util_mean'], 0):>5} "
              f"{fmt(r['gpu_power_mean_w'], 0):>6} {fmt(r['gpu_j_per_MB'], 1):>7}")
    print(f"wrote {args.out / 'block_summary.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

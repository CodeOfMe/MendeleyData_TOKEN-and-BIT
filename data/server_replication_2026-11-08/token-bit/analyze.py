#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Read the CSVs written by monitor.py and print distributions.

Usage:
  python analyze.py                       # last 60 minutes
  python analyze.py --minutes 10
  python analyze.py --since "2026-11-07 11:00"
  python analyze.py --probe-only          # only probe requests
"""

import argparse
import csv
import glob
import os
import sys
from collections import defaultdict, Counter

DIR = os.path.dirname(os.path.abspath(__file__))
# Monitoring data since 2026-11-08 lives in this subfolder; merge it into the
# view so both eras stay visible by default.
SUBDIR = "11.8.new.A"


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def fmt(v, nd=2, suffix=""):
    if v is None or v == "":
        return "-"
    return ("%." + str(nd) + "f") % float(v) + suffix


def fl(v, default=None):
    """Tolerant float(): old/misaligned rows carry strings like 'idle' or 'k8v4'
    in numeric columns; skip those instead of crashing the whole report."""
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return default


def fint(v, default=None):
    f = fl(v)
    return None if f is None else int(f)


def after(ts, since):
    return since is None or ts >= since


def load(name, since, col="ts"):
    rows = []
    dirs = [DIR]
    sub = os.path.join(DIR, SUBDIR)
    if os.path.isdir(sub):
        dirs.append(sub)
    for base in dirs:
        for path in sorted(glob.glob(os.path.join(base, name + "*.csv"))):
            with open(path, "r", encoding="utf-8", newline="") as f:
                rows.extend([r for r in csv.DictReader(f) if after(r.get(col, ""), since)])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=60.0)
    ap.add_argument("--since", default=None)
    ap.add_argument("--probe-only", action="store_true")
    args = ap.parse_args()

    import time as _t
    if args.since:
        since = args.since
    else:
        epoch = _t.time() - args.minutes * 60
        since = _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(epoch))

    reqs = load("requests", since, col="ts_start")
    hw = load("hardware_1s", since)
    pw = load("power_1s", since)
    kv = load("kv_1s", since)
    good = [r for r in kv if r.get("cache_max_tokens")]
    tail = good[-1] if good else None
    if args.probe_only:
        reqs = [r for r in reqs if r["source"] == "probe"]

    print("window: %s .. now   rows: requests=%d hardware=%d power=%d kv=%d"
          % (since, len(reqs), len(hw), len(pw), len(kv)))
    print("")

    # ---- ITL distribution
    samples = load("itl_samples", since)
    if args.probe_only:
        ids = {r["request_id"] for r in reqs}
        samples = [s for s in samples if s["request_id"] in ids]
    itl = [v for s in samples for v in [fl(s["itl_ms"])] if v is not None]
    print("== ITL distribution (client-side, per token arrival) ==")
    if itl:
        n = len(itl)
        print("  samples=%d mean=%.2f p50=%.2f p90=%.2f p95=%.2f p99=%.2f max=%.2f (ms)"
              % (n, sum(itl) / n, pct(itl, .5), pct(itl, .9), pct(itl, .95), pct(itl, .99), max(itl)))
        buckets = defaultdict(int)
        b = 5.0
        for v in itl:
            buckets[int(v // b) * b] += 1
        print("  histogram (%.0f ms buckets, top 12):" % b)
        top = sorted(buckets.items())[:12]
        total = float(n)
        for k, c in top:
            bar = "#" * int(60 * c / max(buckets.values()) + 0.5)
            print("    %6.0f-%6.0f ms  %6d  %5.1f%%  %s" % (k, k + b, c, 100 * c / total, bar))
        if len(buckets) > 12:
            print("    ... %d more buckets" % (len(buckets) - 12))
    else:
        print("  no ITL samples in window")
    print("")

    # ---- per-request
    print("== per-request (queue / TTFT / throughput) ==")
    q = [fl(r["queue_ms"]) for r in reqs if fl(r["queue_ms"]) is not None]
    tt = [fl(r["ttft_ms"]) for r in reqs if fl(r["ttft_ms"]) is not None]
    ds = [fl(r["decode_tok_s"]) for r in reqs if fl(r["decode_tok_s"]) is not None]
    print("  requests=%d  queue: mean=%s p95=%s max=%s ms" %
          (len(reqs), fmt(pct(q, .5) if not q else sum(q) / len(q)),
           fmt(pct(q, .95)), fmt(max(q) if q else None)))
    print("  ttft: mean=%s p95=%s ms   decode tok/s: mean=%s" %
          (fmt(pct(tt, .5) if not tt else sum(tt) / len(tt)), fmt(pct(tt, .95)),
           fmt(pct(ds, .5) if not ds else sum(ds) / len(ds))))
    eng = [fl(r["engine_itl_mean_ms"]) for r in reqs if fl(r["engine_itl_mean_ms"]) is not None]
    if eng:
        print("  engine ITL (decode_ms/output): mean=%s min=%s max=%s ms" %
              (fmt(sum(eng) / len(eng)), fmt(min(eng)), fmt(max(eng))))
    print("")

    # ---- power
    print("== power ==")
    if pw:
        g0 = [fl(r["gpu0_power_w"]) for r in pw if fl(r["gpu0_power_w"]) is not None]
        g1 = [fl(r["gpu1_power_w"]) for r in pw if fl(r["gpu1_power_w"]) is not None]
        mc = [fl(r["machine_est_w"]) for r in pw if fl(r["machine_est_w"]) is not None]
        cp = [fl(r["cpu_est_w"]) for r in pw if fl(r["cpu_est_w"]) is not None]
        if g0:
            print("  GPU0 %-24s mean=%6.1f max=%6.1f W" % (pw[0]["gpu0_name"], sum(g0) / len(g0), max(g0)))
        if g1:
            print("  GPU1 %-24s mean=%6.1f max=%6.1f W" % (pw[0]["gpu1_name"], sum(g1) / len(g1), max(g1)))
        print("  machine estimate: mean=%s max=%s W   (cpu est mean=%s W, note: GPU measured, CPU/baseline estimated)"
              % (fmt(sum(mc) / len(mc), 1), fmt(max(mc), 1), fmt(sum(cp) / len(cp) if cp else None, 1)))
    print("")

    # ---- clock & throttle
    print("== GPU clock / throttle ==")
    for gi in sorted({r["gpu_index"] for r in hw}):
        rows = [r for r in hw if r["gpu_index"] == gi]
        clocks = [fl(r["sm_clock_mhz"]) for r in rows if fl(r["sm_clock_mhz"]) is not None]
        throttled = [r for r in rows if r["throttle_active"] == "1"]
        flags = Counter()
        for r in throttled:
            flags[r["throttle_flags"]] += 1
        print("  GPU %s %-22s sm_clock mean=%.0f max=%.0f min=%.0f MHz  throttled %d/%d s"
              % (gi, rows[0]["gpu_name"],
                 (sum(clocks) / len(clocks)) if clocks else float("nan"),
                 max(clocks) if clocks else float("nan"),
                 min(clocks) if clocks else float("nan"),
                 len(throttled), len(rows)))
        for f, c in flags.most_common(5):
            print("      %s x %ds" % (f, c))
    print("")

    # ---- KV
    print("== live KV / cache ==")
    if kv:
        st = defaultdict(int)
        for r in kv:
            st[r["live_state"] or ("error" if r["error"] else "?")] += 1
        qd = [v for r in kv for v in [fint(r["live_queued"])] if v is not None]
        rec = tail if tail else kv[-1]
        qmax = max(qd) if qd else "-"
        print("  states: %s   queued: max=%s   context=%s   (tail sample %s)" %
              (dict(st), qmax, rec.get("cache_max_tokens"), rec["ts"]))
        reuse = [v for r in kv for v in [fl(r["reused_tokens"])] if v is not None]
        ptt = [v for r in kv for v in [fl(r["prompt_tokens_total"])] if v is not None]
        if reuse and ptt:
            print("  cumulative prompt/hit: %d / %d tokens = %.1f%%  (up to %s)"
                  % (int(reuse[-1]), int(ptt[-1]), 100.0 * reuse[-1] / ptt[-1], rec["ts"]))


if __name__ == "__main__":
    main()

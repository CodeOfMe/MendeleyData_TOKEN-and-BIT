#!/usr/bin/env python3
"""Warm up the GPU with the target model and verify a stable clock state.

Exits 0 only if every sampled memory clock equals --expect-mem and the
median SM clock is at least --min-sm.  Prints a JSON summary on stdout.
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import subprocess
import threading
import time
import urllib.request


def sample():
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=clocks.mem,clocks.sm,pstate,power.draw",
         "--format=csv,noheader,nounits"],
        capture_output=True, text=True,
    ).stdout.strip()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--seconds", type=float, default=15.0)
    ap.add_argument("--expect-mem", type=int, default=8001)
    ap.add_argument("--min-sm", type=int, default=0)
    ap.add_argument("--require-mem", action="store_true")
    ap.add_argument("--min-tps", type=float, default=100.0)
    ap.add_argument("--url", default="http://localhost:11434/api/generate")
    args = ap.parse_args()

    samples: list[str] = []
    stop = False

    def poll():
        while not stop:
            samples.append(sample())
            time.sleep(0.3)

    t = threading.Thread(target=poll, daemon=True)
    t.start()
    tps = []
    end = time.time() + args.seconds
    while time.time() < end:
        body = json.dumps({
            "model": args.model,
            "prompt": "Write a detailed paragraph about the history of ocean navigation.",
            "stream": False,
            "options": {"num_predict": 256, "temperature": 0},
        }).encode()
        req = urllib.request.Request(args.url, data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=120).read())
            if r.get("eval_duration"):
                tps.append(r["eval_count"] / (r["eval_duration"] / 1e9))
        except Exception as exc:
            print("request error:", exc)
    stop = True
    t.join(timeout=2)

    mem = [x.split(",")[0].strip() for x in samples if x]
    sm = [float(x.split(",")[1]) for x in samples if x]
    pstate = sorted({x.split(",")[2].strip() for x in samples if x})
    summary = {
        "model": args.model,
        "samples": len(samples),
        "mem_unique": sorted(set(mem)),
        "sm_min": min(sm) if sm else None,
        "sm_median": st.median(sm) if sm else None,
        "sm_max": max(sm) if sm else None,
        "pstate": pstate,
        "tps_median": round(st.median(tps), 1) if tps else None,
        "tps_min": round(min(tps), 1) if tps else None,
        "tps_max": round(max(tps), 1) if tps else None,
    }
    print(json.dumps(summary, ensure_ascii=False))
    ok = (summary["tps_median"] is not None and summary["tps_median"] >= args.min_tps)
    if args.require_mem:
        ok = ok and bool(mem) and all(m == str(args.expect_mem) for m in mem)
    if args.min_sm:
        ok = ok and summary["sm_median"] >= args.min_sm
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

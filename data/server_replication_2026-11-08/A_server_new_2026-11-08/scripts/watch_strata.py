#!/usr/bin/env python3
"""Read-only companion watchdog for an A rerun.

Polls /metrics during the run and records any request with prompt_tokens above
a threshold (default 2000) that the A client could not have sent.  It never
stops the load generator; it only produces evidence for post-run validation.

Usage:
    STRATA_API_KEY=... python3 watch_strata.py \
        --out runs/.../watch.jsonl --stop-file runs/.../STOP
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def scrape(url: str, key: str, timeout: float):
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://<SERVER_HOST>/metrics")
    ap.add_argument("--api-key-env", default="STRATA_API_KEY")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--stop-file", type=Path, required=True)
    ap.add_argument("--interval", type=float, default=10.0)
    ap.add_argument("--max-prompt-tokens", type=int, default=2000)
    ap.add_argument("--recent-seconds", type=float, default=90.0)
    args = ap.parse_args()

    key = os.environ.get(args.api_key_env, "")
    if not key:
        print(f"{args.api_key_env} is not set", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    seen: set[float] = set()
    started = time.time()
    last_heartbeat = 0.0
    with args.out.open("a", encoding="utf-8") as fh:
        while not args.stop_file.exists():
            now = time.time()
            try:
                data = scrape(args.url, key, timeout=15.0)
                live = data.get("live") or {}
                hw = data.get("hardware") or {}
                long = []
                for q in data.get("requests") or []:
                    t = q.get("time")
                    p = q.get("prompt_tokens") or 0
                    if t is None or p <= args.max_prompt_tokens:
                        continue
                    if now - t <= args.recent_seconds and t not in seen:
                        seen.add(t)
                        long.append({
                            "time": datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"),
                            "prompt_tokens": p,
                            "output_tokens": q.get("output_tokens"),
                            "finish": q.get("finish"),
                        })
                if long:
                    rec = {
                        "kind": "long_request",
                        "ts": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
                        "long": long,
                    }
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
                    print(f"WARNING long request(s): {long}", file=sys.stderr)
                if now - last_heartbeat >= 60.0:
                    last_heartbeat = now
                    fh.write(json.dumps({
                        "kind": "heartbeat",
                        "ts": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
                        "elapsed_s": round(now - started, 1),
                        "state": live.get("state"),
                        "queued": live.get("queued"),
                        "gpu_temp": hw.get("gpu_temp"),
                    }, ensure_ascii=False) + "\n")
                    fh.flush()
            except (urllib.error.HTTPError, urllib.error.URLError, OSError,
                    ValueError, json.JSONDecodeError) as exc:
                fh.write(json.dumps({
                    "kind": "error",
                    "ts": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
                    "error": f"{type(exc).__name__}: {exc}",
                }, ensure_ascii=False) + "\n")
                fh.flush()
            time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

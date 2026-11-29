#!/usr/bin/env python3
"""Poll the Strata gateway's JSON /metrics endpoint into an append-only JSONL.

The endpoint is not Prometheus text: it returns one JSON object containing
engine config, live request state, a bounded per-request ring, cumulative
totals, hardware gauges and a short hardware history.  This poller stores the
raw object exactly as received, plus the client-side receive time and scrape
latency.  It never prints or persists the API key.

Usage:
    STRATA_API_KEY=... python3 strata_metrics_poller.py \
        --url https://<SERVER_HOST>/metrics \
        --out runs/2026-11-07/server \
        --interval 1.0 --stop-file runs/2026-11-07/STOP
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def safe_url(url: str) -> str:
    from urllib.parse import urlsplit, urlunsplit
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = "[" + host + "]"
    if parts.port:
        host += ":" + str(parts.port)
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def scrape(url: str, key: str, timeout: float):
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "application/json")
    started = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        status = getattr(resp, "status", 200)
    received = time.time()
    data = json.loads(body.decode("utf-8", "replace"))
    return status, received - started, data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--api-key-env", default="STRATA_API_KEY")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--stop-file", type=Path)
    ap.add_argument("--node-id", default="strata-server")
    args = ap.parse_args()

    if args.interval <= 0 or args.timeout <= 0:
        print("interval and timeout must be positive", file=sys.stderr)
        return 2
    key = os.environ.get(args.api_key_env, "")
    if not key:
        print(f"{args.api_key_env} is not set", file=sys.stderr)
        return 2
    out: Path = args.out
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        print(f"refusing to overwrite non-empty directory: {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    stop = {"flag": False}

    def on_signal(_signum, _frame):
        stop["flag"] = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    meta = {
        "schema_version": 1,
        "node_id": args.node_id,
        "url": safe_url(args.url),
        "interval_s": args.interval,
        "timeout_s": args.timeout,
        "start_epoch": time.time(),
        "end_epoch": None,
        "counts": {"ok": 0, "error": 0},
        "engine": None,
        "hardware_static": None,
    }
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    seq = 0
    with (out / "metrics.jsonl").open("x", encoding="utf-8") as fh:
        while not stop["flag"]:
            if args.stop_file is not None and Path(args.stop_file).exists():
                break
            tick = time.time()
            try:
                status, latency, data = scrape(args.url, key, args.timeout)
                record = {
                    "schema_version": 1,
                    "seq": seq,
                    "ts": tick,
                    "received_epoch": time.time(),
                    "node_id": args.node_id,
                    "status": "ok",
                    "http_status": status,
                    "latency_ms": latency * 1000.0,
                    "data": data,
                }
                meta["counts"]["ok"] += 1
                if meta["engine"] is None and isinstance(data.get("engine"), dict):
                    meta["engine"] = data["engine"]
                if meta["hardware_static"] is None and isinstance(
                        data.get("hardware_static"), dict):
                    meta["hardware_static"] = data["hardware_static"]
            except (urllib.error.HTTPError, urllib.error.URLError, OSError,
                    ValueError, json.JSONDecodeError) as exc:
                record = {
                    "schema_version": 1,
                    "seq": seq,
                    "ts": tick,
                    "received_epoch": time.time(),
                    "node_id": args.node_id,
                    "status": "error",
                    "reason": type(exc).__name__,
                    "latency_ms": (time.time() - tick) * 1000.0,
                }
                meta["counts"]["error"] += 1
            fh.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            fh.flush()
            seq += 1
            remaining = args.interval - (time.time() - tick)
            while remaining > 0 and not stop["flag"]:
                if args.stop_file is not None and Path(args.stop_file).exists():
                    stop["flag"] = True
                    break
                step = min(0.1, remaining)
                time.sleep(step)
                remaining -= step

    meta["end_epoch"] = time.time()
    meta["counts"]["records"] = seq
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(out), "records": seq, **meta["counts"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Preflight check before a Strata top-up run.

Verifies, for a fixed observation window, that the server is really idle and
that no other long-context traffic is sharing the engine:

  * /ready returns 200
  * /metrics live.state == idle and live.queued == 0
  * no request with prompt_tokens > 2000 completed in the last 10 minutes
  * GPU temperature < 80 C
  * totals.since (engine start time) does not change during the window

Usage:
    STRATA_API_KEY=... python3 preflight_strata.py --minutes 3
    STRATA_API_KEY=... python3 preflight_strata.py --minutes 3 --json

Exit code 0 = safe to start; 1 = not safe.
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

HERE = Path(__file__).resolve().parent
DEFAULT_META = HERE.parent / "server_metrics/meta.json"

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def get_json(url: str, key: str, timeout: float):
    req = urllib.request.Request(url)
    if key:
        req.add_header("Authorization", "Bearer " + key)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8", "replace"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://<SERVER_HOST>/metrics")
    ap.add_argument("--api-key-env", default="STRATA_API_KEY")
    ap.add_argument("--minutes", type=float, default=3.0)
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--recent-minutes", type=float, default=10.0,
                    help="look back this far for long requests")
    ap.add_argument("--max-prompt-tokens", type=int, default=2000)
    ap.add_argument("--max-live-prompt", type=int, default=200,
                    help="allow short live requests (the 25-token monitor probe) up to this")
    ap.add_argument("--max-recent-prompt", type=int, default=200,
                    help="flag completed requests above this in the lookback window")
    ap.add_argument("--max-gpu-temp", type=float, default=80.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--expect-meta", type=Path, default=DEFAULT_META,
                    help="baseline meta.json; compare engine fingerprint")
    args = ap.parse_args()

    key = os.environ.get(args.api_key_env, "")
    if not key:
        print(f"{args.api_key_env} is not set", file=sys.stderr)
        return 2

    base = args.url.rsplit("/", 1)[0]
    ready_url = base + "/ready"

    expected_engine = {}
    if args.expect_meta and args.expect_meta.exists():
        try:
            expected_engine = json.loads(args.expect_meta.read_text()).get("engine") or {}
        except Exception:
            expected_engine = {}
    engine_keys = [k for k in ("model", "version", "context", "kv", "spec",
                               "mtp_max", "lookup", "prefill_cap",
                               "expert_slots") if k in expected_engine]
    engine_checked = False

    problems: list[str] = []
    samples = 0
    idle_samples = 0
    since_values: set[float] = set()
    deadline = time.time() + max(0.0, args.minutes) * 60.0

    while True:
        now = time.time()
        line = {"ts": datetime.fromtimestamp(now).strftime("%H:%M:%S")}
        try:
            status, data = get_json(args.url, key, timeout=20.0)
            line["metrics_http"] = status
            live = data.get("live") or {}
            line["state"] = live.get("state")
            line["queued"] = live.get("queued")
            line["gpu_temp"] = (data.get("hardware") or {}).get("gpu_temp")
            line["gpu_util"] = (data.get("hardware") or {}).get("gpu_util")
            engine = data.get("engine") or {}
            line["model"] = engine.get("model")
            line["version"] = engine.get("version")
            if expected_engine and not engine_checked:
                engine_checked = True
                mismatch = {k: (expected_engine.get(k), engine.get(k))
                            for k in engine_keys
                            if expected_engine.get(k) != engine.get(k)}
                line["engine_mismatch"] = mismatch
                if mismatch:
                    problems.append(f"engine fingerprint mismatch: {mismatch}")
            since = (data.get("totals") or {}).get("since")
            if since is not None:
                since_values.add(round(float(since), 3))
            recent_long = []
            recent_medium = []
            for q in data.get("requests") or []:
                t = q.get("time")
                p = q.get("prompt_tokens") or 0
                if t is None or now - t > args.recent_minutes * 60.0:
                    continue
                if p > args.max_prompt_tokens:
                    recent_long.append({
                        "time": datetime.fromtimestamp(t).strftime("%m-%d %H:%M:%S"),
                        "prompt_tokens": p,
                        "output_tokens": q.get("output_tokens"),
                    })
                elif p > args.max_recent_prompt:
                    recent_medium.append({
                        "time": datetime.fromtimestamp(t).strftime("%m-%d %H:%M:%S"),
                        "prompt_tokens": p,
                        "output_tokens": q.get("output_tokens"),
                    })
            line["recent_long"] = len(recent_long)
            line["recent_medium"] = len(recent_medium)
            state = live.get("state")
            live_prompt = live.get("prompt_total") or live.get("prompt_tokens") or 0
            line["live_prompt"] = live_prompt
            if state not in (None, "idle", "generating"):
                problems.append(f"{line['ts']} live.state={state!r}")
            if state != "idle" and live_prompt > args.max_live_prompt:
                problems.append(f"{line['ts']} live.state={state!r} prompt={live_prompt}>{args.max_live_prompt}")
            if state == "idle":
                idle_samples += 1
            if (live.get("queued") or 0) != 0:
                problems.append(f"{line['ts']} live.queued={live.get('queued')}")
            if recent_long:
                problems.append(f"{line['ts']} {len(recent_long)} long request(s) "
                                f"within {args.recent_minutes:g} min: {recent_long[:3]}")
            if recent_medium:
                problems.append(f"{line['ts']} {len(recent_medium)} request(s) "
                                f">{args.max_recent_prompt} tok within {args.recent_minutes:g} min: "
                                f"{recent_medium[:3]}")
            temp = line.get("gpu_temp")
            if temp is not None and temp >= args.max_gpu_temp:
                problems.append(f"{line['ts']} gpu_temp={temp} >= {args.max_gpu_temp}")
        except (urllib.error.HTTPError, urllib.error.URLError, OSError,
                ValueError, json.JSONDecodeError) as exc:
            line["error"] = f"{type(exc).__name__}: {exc}"
            problems.append(f"{line['ts']} metrics error: {line['error']}")
        try:
            rs, _ = get_json(ready_url, "", timeout=10.0)
            line["ready_http"] = rs
        except Exception as exc:  # noqa: BLE001
            line["ready_http"] = f"{type(exc).__name__}"
            problems.append(f"{line['ts']} /ready failed: {line['ready_http']}")
        samples += 1
        if not args.json:
            print(json.dumps(line, ensure_ascii=False))
        if time.time() >= deadline:
            break
        time.sleep(max(0.0, args.interval))

    if len(since_values) > 1:
        problems.append(f"totals.since changed during window: {sorted(since_values)}")
    if idle_samples == 0:
        problems.append("no idle sample during the window")

    summary = {
        "samples": samples,
        "since_values": sorted(since_values),
        "problems": problems,
        "ready": not problems,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print()
        print("READY" if not problems else "NOT READY")
        for p in problems:
            print(" -", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())

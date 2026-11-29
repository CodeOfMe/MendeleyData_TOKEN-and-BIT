#!/usr/bin/env python3
"""Thin wrapper around the read-only monitoring core of 忠义堂.

This script owns no collection logic: it forwards a contract to
``zhongyitang.monitoring.run_monitor`` and persists the outcome.  The core is
the single implementation, so the experiment package and the standalone
monitor always agree on the sample format.

Key properties:

* the output directory must be new or empty - raw samples are never replaced;
* the process exits non-zero when the collection failed, and the failure stays
  visible in ``result.json``;
* credentials are read from the environment only and never written out.

Usage
-----
    python3 server_probe.py --out captures/run-001 --duration 60 \
        --metrics-url engine=http://127.0.0.1:8000/metrics \
        --metrics-key-env ZYT_ADMIN_KEY --events runs/x/events.jsonl \
        --server-local --node-id server-1 --run-id run-1
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def parse_targets(values, key_env):
    targets = []
    for value in values or []:
        if "=" in value and value.split("=", 1)[0].isidentifier():
            name, url = value.split("=", 1)
        else:
            name, url = "engine", value
        if not url.strip():
            raise ValueError("empty metrics URL")
        target = {"name": name, "url": url.strip()}
        if key_env:
            target["key_env"] = key_env
        targets.append(target)
    return targets


def write_json(path: Path, payload) -> None:
    with path.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()


def read_contract(out: Path) -> dict:
    """The core writes manifest.json; the standalone contract file is optional."""
    for name in ("contract.json", "manifest.json"):
        path = out / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--metrics-url", action="append", default=[])
    parser.add_argument("--metrics-key-env")
    parser.add_argument("--events", type=Path)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--node-id")
    parser.add_argument("--server-local", action="store_true")
    parser.add_argument("--exclusive", action="store_true")
    parser.add_argument("--stop-file", type=Path)
    parser.add_argument("--zyt-source")
    args = parser.parse_args()

    source = args.zyt_source or os.environ.get("ZYT_SOURCE")
    if source:
        resolved = str(Path(source).resolve())
        if resolved not in sys.path:
            sys.path.insert(0, resolved)
    try:
        from zhongyitang.monitoring import run_monitor
    except Exception as exc:  # noqa: BLE001 - the reason must reach the operator
        print(f"monitoring core unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
        write_json(args.out / "result.json", {"status": "error", "reason": type(exc).__name__})
        return 3

    try:
        targets = parse_targets(args.metrics_url, args.metrics_key_env)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        write_json(args.out / "result.json", {"status": "error", "reason": "invalid_metrics_target"})
        return 2

    out = args.out
    try:
        result = run_monitor(
            out,
            duration=args.duration,
            interval=args.interval,
            metrics_targets=targets,
            events=args.events,
            server_local=bool(args.server_local),
            exclusive=bool(args.exclusive),
            node_id=args.node_id,
            run_id=args.run_id or "",
            stop_file=args.stop_file,
        )
    except Exception as exc:  # noqa: BLE001 - failures stay visible and fatal
        print(f"collection failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        write_json(args.out / "result.json", {"status": "error", "reason": type(exc).__name__})
        return 1

    contract = read_contract(out)
    status = result.get("status")
    if status is None:
        status = "error" if result.get("termination") == "error" else "ok"
    samples = result.get("samples", result.get("n_samples"))
    if status == "ok" and samples in (0, None) and result.get("termination") not in ("duration", "stop_file"):
        status = "error"
    payload = dict(result)
    payload.update(status=status, out=str(out), samples=samples,
                   started=result.get("started", contract.get("started", contract.get("start_epoch"))),
                   ended=result.get("ended", contract.get("ended", contract.get("end_epoch"))),
                   server_local=bool(args.server_local), exclusive=bool(args.exclusive),
                   node_id=args.node_id, run_id=args.run_id or "",
                   interval=args.interval, metrics_targets=targets,
                   events=str(args.events) if args.events else None)
    write_json(out / "result.json", payload)

    # The standalone contract file keeps the coverage window machine readable.
    contract_path = out / "contract.json"
    if not contract_path.exists():
        write_json(contract_path, {"started": payload["started"], "ended": payload["ended"],
                                   "interval": args.interval, "metrics_targets": targets,
                                   "events": payload["events"], "server_local": payload["server_local"],
                                   "exclusive": payload["exclusive"], "node_id": args.node_id,
                                   "run_id": payload["run_id"]})
    print(f"collected {samples} samples -> {out}")
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())

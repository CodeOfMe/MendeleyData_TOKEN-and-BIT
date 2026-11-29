#!/usr/bin/env python3
"""Run language-blocked load tests with one continuous telemetry session.

One run produces:

    <out>/events.jsonl            phase and request lifecycle events for the whole run
    <out>/telemetry/               1 Hz server/client samples for the whole run
    <out>/blocks/<tag>/records.jsonl   per-request ledger of every block
    <out>/warmup/c<n>/             warm-up ledger (excluded from the main statistics)
    <out>/timeline.csv             block boundaries for the offline analysis

The telemetry session covers warm-up, every block, every idle gap and the final
drain: it starts before the first request and stops after the last one, so a
per-second sample can always be attributed to a language block.

Usage
-----
    python3 block_runner.py --config config.blocks.json --out runs/2026-11-05
    python3 block_runner.py --config config.blocks.json --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from loadtest_support import append_event, identity, new_directory, prepare_config, write_json  # noqa: E402

CODE_FILES = ("block_runner.py", "loadgen.py", "loadtest_support.py", "server_probe.py")


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def local(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


def sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def build_plan(cfg: dict) -> list[dict]:
    rng_seed = int(cfg.get("run", {}).get("seed", 20261103))
    plan = []
    seq = 0
    for ci, cell in enumerate(cfg["cells"]):
        for r in range(1, int(cell.get("rounds", 3)) + 1):
            langs = list(cell["langs"])
            random.Random(rng_seed + ci * 1000 + r).shuffle(langs)
            for lang in langs:
                seq += 1
                block = {
                    "seq": seq, "cell": cell["name"], "round": r, "lang": lang,
                    "tag": f"{cell['name']}_r{r}_{lang}",
                    "concurrency": int(cell.get("concurrency", 1)),
                    "regime": cell["regime"], "length": cell.get("length", "short"),
                    "sentences": cell.get("sentences"),
                    "block_s": float(cell.get("block_s", 180)),
                }
                if cell.get("request"):
                    block["request"] = dict(cell["request"])
                plan.append(block)
    return plan


# --------------------------------------------------------------------------- #
# telemetry
# --------------------------------------------------------------------------- #
def load_monitor(source_path: str | None):
    """Import the read-only monitoring core, preferring the configured source."""
    candidates = []
    if source_path:
        candidates.append(str(Path(source_path).resolve()))
    env_source = os.environ.get("ZYT_SOURCE")
    if env_source:
        candidates.append(str(Path(env_source).resolve()))
    for candidate in candidates:
        if candidate not in sys.path:
            sys.path.insert(0, candidate)
    from zhongyitang.monitoring import run_monitor

    return run_monitor


class Telemetry:
    """One continuous sampling session for the whole run."""

    def __init__(self, *, out: Path, events: Path, stop_file: Path, monitoring: dict,
                 run_id: str):
        self.out, self.events, self.stop_file = out, events, stop_file
        self.monitoring, self.run_id = monitoring, run_id
        self.result, self.error = None, None
        self.started_epoch = self.ended_epoch = None
        self.thread = None

    def start(self) -> bool:
        source = self.monitoring.get("source_path")
        try:
            run_monitor = load_monitor(source)
        except Exception as exc:  # noqa: BLE001 - the reason must reach the operator
            self.error = f"monitoring_core_unavailable: {type(exc).__name__}: {exc}"
            return False
        targets = list(self.monitoring.get("targets") or [])
        kwargs = dict(duration=None, interval=1.0, metrics_targets=targets,
                      events=self.events, server_local=bool(self.monitoring.get("server_local")),
                      exclusive=bool(self.monitoring.get("exclusive")),
                      node_id=self.monitoring.get("node_id"), run_id=self.run_id,
                      stop_file=self.stop_file)

        def target():
            self.started_epoch = time.time()
            try:
                self.result = run_monitor(self.out, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - surfaced to the caller
                self.error = f"{type(exc).__name__}: {exc}"
            finally:
                self.ended_epoch = time.time()

        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()
        return True

    def wait_ready(self, timeout: float = 30.0) -> bool:
        """Do not send load before the collector produced its first sample."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.error:
                return False
            if (self.out / "samples.jsonl").exists():
                return True
            time.sleep(0.01)
        return False

    def stop(self, timeout: float = 120.0) -> None:
        self.stop_file.parent.mkdir(parents=True, exist_ok=True)
        self.stop_file.write_text("stop\n", encoding="utf-8")
        if self.thread is not None:
            self.thread.join(timeout)

    def contract(self) -> dict:
        for name in ("contract.json", "manifest.json"):
            path = self.out / name
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict):
                    return data
        return {}

    def summary(self) -> dict:
        contract = self.contract()
        started = contract.get("started", contract.get("start_epoch", self.started_epoch))
        ended = contract.get("ended", contract.get("end_epoch", self.ended_epoch))
        status = (self.result or {}).get("status")
        if status is None and self.error is None:
            status = "ok"
        return {"status": status, "error": self.error, "started": started, "ended": ended,
                "samples": (self.result or {}).get("samples", (self.result or {}).get("n_samples")),
                "out": str(self.out)}


# --------------------------------------------------------------------------- #
# load generation
# --------------------------------------------------------------------------- #
def summarize_records(path: Path) -> dict:
    """Summarise a block ledger without ever falling back to a chunk count.

    Unknown token counts stay unknown; bytes of failed requests are not
    counted as delivered; bytes without a token count are kept apart from the
    bytes that can be paired with tokens.
    """
    records = []
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
    active = [r for r in records if r.get("phase") == "active"]
    ok = [r for r in active if r.get("status") == "ok" and r.get("validity") == "valid"]
    n_ok = len(ok)
    n_timeout = sum(1 for r in active if r.get("status") == "timeout")
    n_requests = len(active)
    tokens = None
    paired_bytes = 0
    if ok and all(r.get("visible_tokens") is not None for r in ok):
        tokens = sum(int(r["visible_tokens"]) for r in ok)
        paired_bytes = sum(int(r.get("payload_bytes") or 0) for r in ok)
    delivered = sum(int(r.get("payload_bytes") or 0) for r in ok)
    status = "ok" if ok and tokens is not None and n_requests == n_ok else "partial"
    return {"n_requests": n_requests, "n_ok": n_ok, "n_timeout": n_timeout,
            "tokens": tokens, "bytes": delivered, "paired_bytes": paired_bytes,
            "status": status}


def run_loadgen(cfg: dict, point: dict, out_dir: Path, manifest_dir: Path, env: dict,
                *, duration: float, warmup: float, tag: str, lang: str,
                timeout: float = 30.0) -> int:
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_cfg = out_dir.parent / f"_{tag}.config.json"
    tmp_cfg.write_text(json.dumps({**cfg, "points": [point]}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    cmd = [sys.executable, str(HERE / "loadgen.py"),
           "--config", str(tmp_cfg), "--point", point["name"], "--out", str(out_dir),
           "--workload", str(manifest_dir), "--langs", lang, "--length", point["length"],
           "--duration", str(duration), "--warmup", str(warmup),
           "--concurrency", str(point["concurrency"]), "--tag", tag,
           "--timeout", str(timeout)]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-2000:])
        sys.stderr.write(proc.stderr[-2000:])
    return proc.returncode


def manifest_hashes(workload: Path, lengths) -> dict:
    return {f"manifest_{length}.jsonl": sha256(workload / f"manifest_{length}.jsonl")
            for length in sorted(set(lengths))}


def make_point(block: dict, *, phase: str, warmup: float, duration: float) -> dict:
    point = {"name": block["tag"], "mode": "closed", "concurrency": block["concurrency"],
             "regime": block["regime"], "length": block["length"], "warmup_s": warmup,
             "duration_s": duration, "langs": [block["lang"]], "lang": block["lang"],
             "cell": block["cell"], "experiment_round": block["round"],
             "block_id": block["tag"], "phase": phase}
    if block.get("sentences"):
        point["sentences"] = int(block["sentences"])
    if block.get("request"):
        point["request"] = dict(block["request"])
    return point


def write_timeline(rows: list[dict], out_root: Path) -> None:
    import csv
    fields = ["seq", "cell", "round", "lang", "tag", "regime", "length", "concurrency",
              "epoch_start", "epoch_end", "status", "n_requests", "n_ok", "n_timeout",
              "tokens", "bytes", "send_lag_p95_ms", "dir"]
    with (out_root / "timeline.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    with (out_root / "markers.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["epoch", "local_time", "event", "cell", "round", "lang", "tag"])
        for r in rows:
            w.writerow([f"{r['epoch_start']:.3f}", local(r["epoch_start"]),
                        "block_start", r["cell"], r["round"], r["lang"], r["tag"]])
            w.writerow([f"{r['epoch_end']:.3f}", local(r["epoch_end"]),
                        "block_end", r["cell"], r["round"], r["lang"], r["tag"]])
    lines = ["# timeline (local wall clock)", "",
             "| seq | start | end | cell | round | lang | requests | tokens | bytes |",
             "|---:|---|---|---|---:|---|---:|---:|---:|"]
    for r in rows:
        lines.append(f"| {r['seq']} | {local(r['epoch_start'])} | {local(r['epoch_end'])} | "
                     f"{r['cell']} | {r['round']} | {r['lang']} | {r['n_requests']} | "
                     f"{'' if r['tokens'] is None else int(r['tokens'])} | {int(r['bytes'])} |")
    (out_root / "timeline.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=HERE / "config.blocks.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workload", type=Path, default=HERE / "workload")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-probe", action="store_true",
                    help="do not collect telemetry; the run is then not complete evidence")
    args = ap.parse_args()

    raw_cfg = load_json(args.config)
    cfg, env = prepare_config(raw_cfg)
    env.pop("LOADTEST_RUNTIME_CONFIG", None)
    plan = build_plan(cfg)
    run_cfg = cfg.get("run", {})
    gap_s = float(run_cfg.get("gap_s", 20))
    warmup_s = float(run_cfg.get("warmup_s", 300))
    warmup_short_s = float(run_cfg.get("warmup_short_s", 60))
    request_timeout = float(run_cfg.get("request_timeout_s", 30))

    for length in sorted({b["length"] for b in plan}):
        if not (args.workload / f"manifest_{length}.jsonl").exists():
            sys.exit(f"missing {args.workload / f'manifest_{length}.jsonl'}; run workload_build.py")

    print(f"plan: {len(plan)} blocks, {sum(b['block_s'] for b in plan)/60:.1f} min of load, "
          f"{len(cfg['cells'])} cells")
    if args.dry_run:
        for b in plan:
            print(f"  {b['seq']:3d} {b['tag']:45s} c={b['concurrency']} {b['regime']:12s} "
                  f"{b['block_s']:.0f}s")
        return 0

    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        sys.exit(f"refusing to overwrite a non-empty run directory: {args.out}")
    new_directory(args.out)

    run_id = uuid.uuid4().hex
    events_path = args.out / "events.jsonl"
    events_path.touch()
    cfg["_run_id"] = run_id
    cfg["_events_path"] = str(events_path)
    write_json(args.out / "config_used.json", cfg)
    (args.out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    monitoring = dict(cfg.get("monitoring") or {})
    telemetry = None
    telemetry_error = None
    if args.no_probe:
        telemetry_error = "telemetry disabled: --no-probe"
    else:
        telemetry = Telemetry(out=args.out / "telemetry", events=events_path,
                              stop_file=args.out / "telemetry.stop", monitoring=monitoring,
                              run_id=run_id)
        if not telemetry.start():
            telemetry_error = telemetry.error
        elif not telemetry.wait_ready():
            telemetry_error = telemetry.error or "telemetry did not produce a first sample"
            telemetry.stop()

    meta = {"run_id": run_id, "model": cfg.get("model"), "endpoint": cfg.get("endpoint"),
            "hostname": socket.gethostname(), "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "config": str(args.config), "config_sha256": sha256(args.config),
            "code_sha256": {name: sha256(HERE / name) for name in CODE_FILES},
            "manifest_sha256": manifest_hashes(args.workload, [b["length"] for b in plan]),
            "cells": [c["name"] for c in cfg["cells"]], "warmup_s": warmup_s, "gap_s": gap_s,
            "telemetry_complete": False, "telemetry_error": telemetry_error,
            "events": str(events_path)}
    write_json(args.out / "run_meta.json", meta)

    rows = []
    warmed_conc = None
    aborted = False
    for index, block in enumerate(plan):
        if telemetry is not None and telemetry.error:
            print(f"ABORT: telemetry failed: {telemetry.error}", file=sys.stderr)
            aborted = True
            break
        if block["concurrency"] != warmed_conc:
            warm = warmup_s if warmed_conc is None else warmup_short_s
            warmed_conc = block["concurrency"]
            if warm > 0:
                tag = f"warmup_c{block['concurrency']}"
                print(f"[{local(time.time())}] warmup {warm:.0f}s at c={block['concurrency']}")
                warm_point = make_point(block, phase="warmup", warmup=warm, duration=0.0)
                warm_point["name"] = tag
                code = run_loadgen(cfg, warm_point, args.out / "warmup" / f"c{block['concurrency']}",
                                   args.workload, env, duration=0.0, warmup=warm, tag=tag,
                                   lang=block["lang"], timeout=request_timeout)
                if code != 0:
                    print(f"ABORT: warm-up failed for c={block['concurrency']}", file=sys.stderr)
                    aborted = True
                    break
        if index > 0:
            append_event(events_path, dict(event="phase", epoch=time.time(), run_id=run_id,
                                           cell=block["cell"], round=block["round"],
                                           block_id=block["tag"], lang=block["lang"], phase="gap"))
            time.sleep(gap_s)

        print(f"[{local(time.time())}] START {block['tag']}  c={block['concurrency']} {block['regime']}")
        point = make_point(block, phase="active", warmup=0.0, duration=block["block_s"])
        bdir = args.out / "blocks" / block["tag"]
        t0 = time.time()
        code = run_loadgen(cfg, point, bdir, args.workload, env, duration=block["block_s"],
                           warmup=0.0, tag=block["tag"], lang=block["lang"],
                           timeout=request_timeout)
        t1 = time.time()
        if code != 0:
            print(f"ABORT: block {block['tag']} failed", file=sys.stderr)
            aborted = True
            break
        print(f"[{local(time.time())}] END   {block['tag']}  ({t1 - t0:.1f}s)")

        block_meta = {}
        meta_path = bdir / "meta.json"
        if meta_path.exists():
            try:
                block_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                block_meta = {}
        summary = summarize_records(bdir / "records.jsonl")
        rows.append({"seq": block["seq"], "cell": block["cell"], "round": block["round"],
                     "lang": block["lang"], "tag": block["tag"], "regime": block["regime"],
                     "length": block["length"], "concurrency": block["concurrency"],
                     "epoch_start": block_meta.get("rec_start_epoch", t0),
                     "epoch_end": block_meta.get("rec_end_epoch", t1),
                     "status": "ok" if summary["status"] == "ok" else "partial",
                     "n_requests": summary["n_requests"], "n_ok": summary["n_ok"],
                     "n_timeout": summary["n_timeout"], "tokens": summary["tokens"],
                     "bytes": summary["bytes"],
                     "send_lag_p95_ms": block_meta.get("send_lag_p95_ms"),
                     "dir": str(bdir)})
        write_timeline(rows, args.out)

    append_event(events_path, dict(event="phase", epoch=time.time(), run_id=run_id,
                                   phase="end", scope="run"))

    telemetry_summary = None
    if telemetry is not None:
        telemetry.stop()
        telemetry_summary = telemetry.summary()
        meta["telemetry"] = telemetry_summary
        meta["telemetry_error"] = telemetry_summary.get("error")
    write_json(args.out / "run_meta.json", meta, exclusive=False)

    if telemetry_summary and telemetry_summary.get("error") is None:
        request_epochs = [e["epoch"] for e in
                          [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
                          if e.get("event") in ("request_start", "request_end") and e.get("epoch")]
        started, ended = telemetry_summary.get("started"), telemetry_summary.get("ended")
        covered = (not request_epochs or started is None or ended is None
                   or (started <= min(request_epochs) and ended >= max(request_epochs)))
        meta["telemetry_complete"] = bool(telemetry_summary.get("status") == "ok" and covered
                                          and telemetry_summary.get("samples"))
        write_json(args.out / "run_meta.json", meta, exclusive=False)

    print(f"done: {len(rows)} blocks -> {args.out / 'timeline.csv'}")
    if not meta["telemetry_complete"]:
        print(f"WARNING: telemetry is not complete: {meta.get('telemetry_error') or 'coverage not proven'}",
              file=sys.stderr)
    return 1 if aborted else 0


if __name__ == "__main__":
    sys.exit(main())

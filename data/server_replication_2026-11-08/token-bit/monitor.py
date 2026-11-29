#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Strata monitor - ITL distribution, per-request queueing, live KV, machine power, GPU clock/throttle.

Everything is written as CSV under --out (default <WINDOWS_USER_PROFILE>\Desktop\token-bit).
Timestamps are local machine time with second precision (`ts`); `ms` carries the sub-second
part so ITL rows can still be ordered exactly.

Sources
  hardware_1s.csv  nvidia-smi per GPU per second (clock, throttle flags, power, temp, PCIe)
  power_1s.csv     machine power: GPU measured + CPU estimate + baseline estimate
  kv_1s.csv        live KV / cache state from http://127.0.0.1:8091/metrics
  requests.csv     one row per request seen by the proxy or the probe
  itl_hist.csv     per-request ITL histogram buckets
  itl_samples.csv  raw per-token ITL samples
  summary_1m.csv   per-minute aggregates

Run:
  python monitor.py
  python monitor.py --listen-port 8092 --probe-interval 15 --hist-bucket-ms 5
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STOP = threading.Event()
LOCK = threading.RLock()

# ---------------------------------------------------------------- schemas

GPU_FIELDS = [
    "index", "name", "pstate", "fan.speed", "temperature.gpu",
    "clocks.current.sm", "clocks.current.memory", "clocks.max.sm",
    "power.draw", "power.limit",
    "clocks_event_reasons.active",
    "clocks_event_reasons.gpu_idle",
    "clocks_event_reasons.applications_clocks_setting",
    "clocks_event_reasons.sw_power_cap",
    "clocks_event_reasons.hw_slowdown",
    "clocks_event_reasons.hw_thermal_slowdown",
    "clocks_event_reasons.hw_power_brake_slowdown",
    "clocks_event_reasons.sw_thermal_slowdown",
    "clocks_event_reasons.sync_boost",
    "pcie.link.gen.current", "pcie.link.width.current",
    "utilization.gpu", "utilization.memory",
    "memory.used", "memory.total",
]
THROTTLE_FLAGS = [f for f in GPU_FIELDS if f.startswith("clocks_event_reasons.")
                  and f != "clocks_event_reasons.active"]

SCHEMA = {
    "hardware_1s": ["ts", "ms", "gpu_index", "gpu_name", "pstate", "fan_pct", "temp_c",
                    "sm_clock_mhz", "mem_clock_mhz", "max_sm_clock_mhz", "power_w", "power_limit_w",
                    "throttle_hex", "throttle_flags", "throttle_active",
                    "pcie_gen", "pcie_width", "util_gpu_pct", "util_mem_pct",
                    "mem_used_mib", "mem_total_mib"],
    "power_1s": ["ts", "ms", "gpu0_name", "gpu0_power_w", "gpu1_name", "gpu1_power_w",
                 "gpu_total_w", "cpu_load_pct", "cpu_est_w", "cpu_model", "cpu_tdp_w",
                 "baseline_w", "machine_est_w", "gpu_share_pct", "cpu_load_source",
                 "measured_only_w"],
    "kv_1s": ["ts", "ms", "metrics_age_s", "live_state", "live_queued", "live_phase",
              "live_prompt_tokens", "live_prompt_read", "live_prompt_total", "live_generated",
              "live_max_tokens", "live_elapsed_s", "live_tok_s", "live_tok_s_mean",
              "live_prefill_tok_s_mean", "cache_max_tokens", "kv_resident", "kv_kv",
              "expert_slots", "expert_cache_mib", "expert_slots_primary", "expert_cache_primary_mib",
              "conv_cache_enabled", "conv_cache_mib", "conv_cache_slots", "conv_parked",
              "conv_bytes", "conv_evictions", "conv_parks", "conv_restores",
              "vram_free_mib", "arena_mib", "prefill_cap", "prefill_stages",
              "requests_total", "requests_reused", "reused_tokens", "prompt_tokens_total",
              "gpu_util_pct", "gpu_mem_used_mib", "gpu_temp_c", "gpu_power_w", "cpu_load_pct",
              "error"],
    "requests": ["request_id", "source", "endpoint", "stream", "http_status",
                 "ts_start", "ms_start", "ts_end", "ms_end",
                 "wall_ms", "queue_ms", "ttft_ms", "engine_prompt_ms", "engine_decode_ms",
                 "engine_itl_mean_ms", "prompt_tokens", "prompt_read", "reused", "output_tokens",
                 "hit_rate", "decode_tok_s", "prompt_tok_s", "drafts_offered", "drafts_accepted",
                 "accept_rate", "finish", "itl_n", "itl_mean_ms", "itl_p50_ms", "itl_p90_ms",
                 "itl_p95_ms", "itl_p99_ms", "itl_max_ms", "itl_min_ms", "itl_std_ms",
                 "chunks", "tokens_per_chunk", "queued_at_start", "error"],
    "itl_hist": ["ts", "ms", "request_id", "source", "bucket_start_ms", "count"],
    "itl_samples": ["ts", "ms", "request_id", "source", "token_index", "chunk_seq",
                    "itl_ms", "tokens_in_chunk", "phase"],
    "summary_1m": ["minute", "rows", "requests", "itl_samples",
                   "itl_mean_ms", "itl_p50_ms", "itl_p90_ms", "itl_p95_ms", "itl_p99_ms", "itl_max_ms",
                   "queue_mean_ms", "queue_p95_ms", "queue_max_ms",
                   "ttft_mean_ms", "ttft_p95_ms",
                   "prompt_tokens", "output_tokens", "prompt_tok_s_mean", "decode_tok_s_mean",
                   "hit_rate_mean", "engine_active_s", "queued_max",
                   "gpu0_w_mean", "gpu1_w_mean", "gpu_total_w_mean", "machine_est_w_mean",
                   "cpu_load_mean", "cpu_est_w_mean",
                   "v100_sm_clock_mean", "v100_sm_clock_max", "throttle_active_s",
                   "kv_tokens_mean", "kv_hit_rate_mean"],
}

CFG = None
W = {}
MIN = {}
STATE = {"in_flight": 0, "queued_at_start": 0, "req_seq": 0, "conn": None}


# ---------------------------------------------------------------- helpers

def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def r2(v):
    return None if v is None else round(v, 2)


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def stamp(t):
    ms = int(round((t - int(t)) * 1000))
    if ms == 1000:
        ms = 999
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), ms


def minute_key(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


class Writer:
    def __init__(self, name):
        self.name = name
        self.fields = SCHEMA[name]
        self.date = None
        self.f = None
        self.w = None

    def _path(self, date):
        if CFG.rotate_daily:
            return os.path.join(CFG.out, "%s_%s.csv" % (self.name, date))
        return os.path.join(CFG.out, self.name + ".csv")

    def _migrate(self, path):
        """Rewrite a CSV whose header predates the current schema.

        Fields get added/reordered over time (e.g. kv_1s gained metrics_age_s).
        Rows appended under an old header end up shifted left, which corrupts
        column meaning for every viewer. Map each row by its own width and
        rewrite everything under the current header."""
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                lines = [ln for ln in f.read().splitlines(True) if ln.strip()]
        except OSError:
            return
        if not lines:
            return
        old_fields = next(csv.reader([lines[0]]), [])
        if old_fields == self.fields:
            return
        sys.stderr.write("writer: header mismatch in %s (%d cols, schema has %d) -> migrating\n"
                         % (os.path.basename(path), len(old_fields), len(self.fields)))
        rows = []
        for line in lines[1:]:
            vals = next(csv.reader([line]), None)
            if not vals:
                continue
            if len(vals) == len(self.fields):
                rows.append(dict(zip(self.fields, vals)))
            elif len(vals) == len(old_fields) and old_fields:
                rows.append(dict(zip(old_fields, vals)))
            else:
                vals += [""] * (len(self.fields) - len(vals))
                rows.append(dict(zip(self.fields, vals)))
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=self.fields)
            w.writeheader()
            for d in rows:
                w.writerow(d)

    def _open(self, date):
        if self.f:
            try:
                self.f.close()
            except Exception:
                pass
        path = self._path(date)
        fresh = not os.path.exists(path) or os.path.getsize(path) == 0
        if not fresh:
            self._migrate(path)
        self.f = open(path, "a", encoding="utf-8", newline="")
        self.w = csv.DictWriter(self.f, fieldnames=self.fields)
        if fresh:
            self.w.writeheader()
        self.date = date

    def row(self, d):
        with LOCK:
            date = time.strftime("%Y-%m-%d")
            if date != self.date:
                self._open(date)
            self.w.writerow({k: ("" if d.get(k) is None else d.get(k)) for k in self.fields})
            self.f.flush()

    def close(self):
        if self.f:
            try:
                self.f.close()
            except Exception:
                pass


def open_all():
    for name in SCHEMA:
        W[name] = Writer(name)


def reset_minute(t):
    MIN.clear()
    MIN["minute"] = minute_key(t)
    MIN["rows"] = 0
    MIN["requests"] = 0
    MIN["itl"] = []
    MIN["queue"] = []
    MIN["ttft"] = []
    MIN["prompt_tokens"] = 0
    MIN["output_tokens"] = 0
    MIN["prompt_tok_s"] = []
    MIN["decode_tok_s"] = []
    MIN["hit_rate"] = []
    MIN["engine_active_s"] = 0.0
    MIN["queued_max"] = 0
    MIN["kv_tokens"] = []
    MIN["cpu_load"] = []
    MIN["cpu_est_w"] = []
    MIN["machine_est_w"] = []
    MIN["gpu_w"] = {}
    MIN["gpu_util"] = {}
    MIN["sm_clock"] = {}
    MIN["throttle_s"] = {}
    MIN["kv_hit_rate"] = []


def flush_minute(t):
    if MIN.get("rows", 0) == 0 and MIN.get("requests", 0) == 0:
        return
    row = {"minute": MIN["minute"], "rows": MIN["rows"], "requests": MIN["requests"],
           "itl_samples": len(MIN["itl"])}
    for q, key in ((0.5, "itl_p50_ms"), (0.9, "itl_p90_ms"), (0.95, "itl_p95_ms"), (0.99, "itl_p99_ms")):
        row[key] = r2(pct(MIN["itl"], q))
    row["itl_mean_ms"] = r2(sum(MIN["itl"]) / len(MIN["itl"])) if MIN["itl"] else None
    row["itl_max_ms"] = r2(max(MIN["itl"])) if MIN["itl"] else None
    row["queue_mean_ms"] = r2(sum(MIN["queue"]) / len(MIN["queue"])) if MIN["queue"] else None
    row["queue_p95_ms"] = r2(pct(MIN["queue"], 0.95))
    row["queue_max_ms"] = r2(max(MIN["queue"])) if MIN["queue"] else None
    row["ttft_mean_ms"] = r2(sum(MIN["ttft"]) / len(MIN["ttft"])) if MIN["ttft"] else None
    row["ttft_p95_ms"] = r2(pct(MIN["ttft"], 0.95))
    row["prompt_tokens"] = MIN["prompt_tokens"]
    row["output_tokens"] = MIN["output_tokens"]
    row["prompt_tok_s_mean"] = r2(sum(MIN["prompt_tok_s"]) / len(MIN["prompt_tok_s"])) if MIN["prompt_tok_s"] else None
    row["decode_tok_s_mean"] = r2(sum(MIN["decode_tok_s"]) / len(MIN["decode_tok_s"])) if MIN["decode_tok_s"] else None
    row["hit_rate_mean"] = r2(sum(MIN["hit_rate"]) / len(MIN["hit_rate"])) if MIN["hit_rate"] else None
    row["engine_active_s"] = r2(MIN["engine_active_s"])
    row["queued_max"] = MIN["queued_max"]
    for i in sorted(MIN["gpu_w"]):
        row["gpu%d_w_mean" % i] = r2(sum(MIN["gpu_w"][i]) / len(MIN["gpu_w"][i])) if MIN["gpu_w"][i] else None
    tot = [sum(v) for v in zip(*[MIN["gpu_w"][i] for i in sorted(MIN["gpu_w"])])] if MIN["gpu_w"] else []
    row["gpu_total_w_mean"] = r2(sum(tot) / len(tot)) if tot else None
    row["machine_est_w_mean"] = r2(sum(MIN["machine_est_w"]) / len(MIN["machine_est_w"])) if MIN["machine_est_w"] else None
    row["cpu_load_mean"] = r2(sum(MIN["cpu_load"]) / len(MIN["cpu_load"])) if MIN["cpu_load"] else None
    row["cpu_est_w_mean"] = r2(sum(MIN["cpu_est_w"]) / len(MIN["cpu_est_w"])) if MIN["cpu_est_w"] else None
    row["v100_sm_clock_mean"] = r2(sum(MIN["sm_clock"]) / len(MIN["sm_clock"])) if MIN["sm_clock"] else None
    row["v100_sm_clock_max"] = r2(max(MIN["sm_clock"])) if MIN["sm_clock"] else None
    row["throttle_active_s"] = r2(sum(MIN["throttle_s"].values()))
    row["kv_tokens_mean"] = r2(sum(MIN["kv_tokens"]) / len(MIN["kv_tokens"])) if MIN["kv_tokens"] else None
    row["kv_hit_rate_mean"] = r2(sum(MIN["kv_hit_rate"]) / len(MIN["kv_hit_rate"])) if MIN["kv_hit_rate"] else None
    W["summary_1m"].row(row)
    reset_minute(t)


# ---------------------------------------------------------------- sampling

def nvidia_sample():
    cmd = ["nvidia-smi", "--query-gpu=" + ",".join(GPU_FIELDS), "--format=csv,noheader,nounits"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except Exception as e:
        return [], "nvidia-smi: %s" % e
    rows = []
    for line in p.stdout.strip().splitlines():
        vals = [v.strip() for v in line.split(",")]
        if len(vals) != len(GPU_FIELDS):
            continue
        rows.append(dict(zip(GPU_FIELDS, vals)))
    if not rows:
        return [], (p.stderr.strip() or "no gpu rows")
    return rows, None


def fetch_metrics():
    """Persistent keep-alive connection:reuse avoids the accept backlog that the
    busy engine's listening socket triggers (WinError 10061). Bounded retries."""
    for attempt in (1, 2):
        conn = STATE["conn"]
        if conn is None:
            conn = http.client.HTTPConnection(CFG.upstream_host, CFG.upstream_port, timeout=3)
        try:
            conn.request("GET", "/metrics", headers={"Accept": "application/json"})
            resp = conn.getresponse()
            body = resp.read()
            if resp.status != 200:
                conn.close()
                STATE["conn"] = None
                return None, "http %d" % resp.status
            STATE["conn"] = conn
            return json.loads(body.decode("utf-8")), None
        except Exception as e:
            try:
                conn.close()
            except Exception:
                pass
            STATE["conn"] = None
            if attempt == 2:
                return None, str(e)
            time.sleep(0.25)
    return None, "unreachable"


def cpu_est_w(load):
    """Linear TDP model: idle floor + load * (TDP - floor). Estimate, not a measurement."""
    if load is None:
        return None
    return CFG.cpu_idle_w + max(0.0, min(100.0, load)) / 100.0 * (CFG.cpu_tdp_w - CFG.cpu_idle_w)


def metrics_loop():
    """Dedicated thread: /metrics can hang for seconds while the engine serves a
    request; keep it away from the 1Hz hardware sampler."""
    while not STOP.is_set():
        t = time.time()
        m, err = fetch_metrics()
        with LOCK:
            STATE["metrics"] = m
            STATE["metrics_err"] = err
            STATE["metrics_at"] = t
        dt = CFG.interval - (time.time() - t)
        if dt > 0.05:
            STOP.wait(dt)


def sample_once():
    t0 = time.time()
    gpus, hw_err = nvidia_sample()
    with LOCK:
        m = STATE.get("metrics")
        kv_err = STATE.get("metrics_err")
        metrics_at = STATE.get("metrics_at")
    ts, ms = stamp(t0)

    for g in gpus:
        flags = [f.split(".")[-1] for f in THROTTLE_FLAGS if g[f] == "Active"]
        real = [f for f in flags if f != "gpu_idle"]
        W["hardware_1s"].row({
            "ts": ts, "ms": ms,
            "gpu_index": int(g["index"]), "gpu_name": g["name"], "pstate": g["pstate"],
            "fan_pct": g["fan.speed"], "temp_c": num(g["temperature.gpu"]),
            "sm_clock_mhz": num(g["clocks.current.sm"]), "mem_clock_mhz": num(g["clocks.current.memory"]),
            "max_sm_clock_mhz": num(g["clocks.max.sm"]),
            "power_w": num(g["power.draw"]), "power_limit_w": num(g["power.limit"]),
            "throttle_hex": g["clocks_event_reasons.active"],
            "throttle_flags": "|".join(flags),
            "throttle_active": 1 if real else 0,
            "pcie_gen": num(g["pcie.link.gen.current"]), "pcie_width": num(g["pcie.link.width.current"]),
            "util_gpu_pct": num(g["utilization.gpu"]), "util_mem_pct": num(g["utilization.memory"]),
            "mem_used_mib": num(g["memory.used"]), "mem_total_mib": num(g["memory.total"]),
        })

    # machine power: GPU is measured, CPU and baseline are estimates
    gpu_w = {}
    for g in gpus:
        gpu_w[int(g["index"])] = num(g["power.draw"])
    gpu_total = sum(v for v in gpu_w.values() if v is not None)
    load = None
    if m:
        load = num((m.get("hardware") or {}).get("cpu"))
        load_src = "metrics"
    else:
        load_src = "none"
    cw = cpu_est_w(load)
    machine = (gpu_total + (cw or 0.0) + CFG.baseline_w)
    W["power_1s"].row({
        "ts": ts, "ms": ms,
        "gpu0_name": gpus[0]["name"] if len(gpus) > 0 else "",
        "gpu0_power_w": gpu_w.get(int(gpus[0]["index"])) if len(gpus) > 0 else None,
        "gpu1_name": gpus[1]["name"] if len(gpus) > 1 else "",
        "gpu1_power_w": gpu_w.get(int(gpus[1]["index"])) if len(gpus) > 1 else None,
        "gpu_total_w": r2(gpu_total),
        "cpu_load_pct": r2(load), "cpu_est_w": r2(cw),
        "cpu_model": "Intel Xeon E5-2699 v3", "cpu_tdp_w": CFG.cpu_tdp_w,
        "baseline_w": CFG.baseline_w,
        "machine_est_w": r2(machine),
        "gpu_share_pct": r2(100.0 * gpu_total / machine) if machine else None,
        "cpu_load_source": load_src,
        "measured_only_w": r2(gpu_total),
    })

    if m:
        live = m.get("live") or {}
        eng = m.get("engine") or {}
        cc = m.get("conversation_cache") or {}
        hw = m.get("hardware") or {}
        age = r2(time.time() - metrics_at) if metrics_at else None
        W["kv_1s"].row({
            "ts": ts, "ms": ms, "metrics_age_s": age,
            "live_state": live.get("state"), "live_queued": live.get("queued"),
            "live_phase": live.get("phase"),
            "live_prompt_tokens": live.get("prompt_tokens"), "live_prompt_read": live.get("prompt_read"),
            "live_prompt_total": live.get("prompt_total"), "live_generated": live.get("generated"),
            "live_max_tokens": live.get("max_tokens"), "live_elapsed_s": live.get("elapsed_s"),
            "live_tok_s": live.get("tok_s"), "live_tok_s_mean": live.get("tok_s_mean"),
            "live_prefill_tok_s_mean": live.get("prefill_tok_s_mean"),
            "cache_max_tokens": eng.get("context"), "kv_resident": eng.get("kv_resident"),
            "kv_kv": eng.get("kv"),
            "expert_slots": eng.get("expert_slots"), "expert_cache_mib": eng.get("expert_cache_mib"),
            "expert_slots_primary": eng.get("expert_slots_primary"),
            "expert_cache_primary_mib": eng.get("expert_cache_primary_mib"),
            "conv_cache_enabled": 1 if cc.get("enabled") else 0,
            "conv_cache_mib": cc.get("budget_mib"), "conv_cache_slots": cc.get("slots"),
            "conv_parked": cc.get("parked"), "conv_bytes": cc.get("bytes"),
            "conv_evictions": cc.get("evictions"), "conv_parks": cc.get("parks"),
            "conv_restores": cc.get("restores"),
            "vram_free_mib": eng.get("vram_free_mib"), "arena_mib": eng.get("arena_mib"),
            "prefill_cap": eng.get("prefill_cap"), "prefill_stages": eng.get("prefill_stages"),
            "requests_total": cc.get("requests"), "requests_reused": cc.get("requests_reused"),
            "reused_tokens": cc.get("reused_tokens"), "prompt_tokens_total": cc.get("prompt_tokens"),
            "gpu_util_pct": hw.get("gpu_util"),
            "gpu_mem_used_mib": r2((num(hw.get("gpu_mem_used")) or 0) / 1048576.0),
            "gpu_temp_c": hw.get("gpu_temp"), "gpu_power_w": hw.get("gpu_power"),
            "cpu_load_pct": r2(num(hw.get("cpu"))),
            "error": "",
        })
        STATE["queued_at_start"] = live.get("queued") or 0
    else:
        W["kv_1s"].row({"ts": ts, "ms": ms, "metrics_age_s": None, "error": kv_err})

    # minute accumulator
    if minute_key(t0) != MIN["minute"]:
        flush_minute(t0)
    MIN["rows"] += 1
    if m:
        live = m.get("live") or {}
        if live.get("state") and live.get("state") != "idle":
            MIN["engine_active_s"] += CFG.interval
        MIN["queued_max"] = max(MIN["queued_max"], live.get("queued") or 0)
        pt = live.get("prompt_total")
        if pt is not None:
            MIN["kv_tokens"].append(pt + (live.get("generated") or 0))
        cc = m.get("conversation_cache") or {}
        if cc.get("prompt_tokens"):
            MIN["kv_hit_rate"].append(100.0 * (cc.get("reused_tokens") or 0) / cc["prompt_tokens"])
        if num(m.get("hardware", {}).get("cpu")) is not None:
            MIN["cpu_load"].append(num(m["hardware"]["cpu"]))
    if gpu_total:
        MIN["machine_est_w"].append(machine)
    if cw is not None:
        MIN["cpu_est_w"].append(cw)
    for g in gpus:
        i = int(g["index"])
        MIN["gpu_w"].setdefault(i, []).append(num(g["power.draw"]))
        MIN["gpu_util"].setdefault(i, []).append(num(g["utilization.gpu"]))
        MIN["sm_clock"].setdefault(i, []).append(num(g["clocks.current.sm"]))
        MIN["throttle_s"].setdefault(i, 0)
        if any(g[f] == "Active" and f != "clocks_event_reasons.gpu_idle" for f in THROTTLE_FLAGS):
            MIN["throttle_s"][i] += 1
    if hw_err:
        MIN.setdefault("errors", []).append(hw_err)


def sampler_loop():
    reset_minute(time.time())
    while not STOP.is_set():
        t0 = time.time()
        try:
            sample_once()
        except Exception:
            sys.stderr.write("sampler:\n" + traceback.format_exc() + "\n")
        dt = CFG.interval - (time.time() - t0)
        if dt > 0:
            STOP.wait(dt)
    flush_minute(time.time())


# ---------------------------------------------------------------- request recording

def record_request(rec, samples, hist):
    W["requests"].row(rec)
    for bucket, cnt in sorted(hist.items()):
        W["itl_hist"].row({"ts": rec["ts_end"], "ms": rec["ms_end"], "request_id": rec["request_id"],
                           "source": rec["source"], "bucket_start_ms": bucket, "count": cnt})
    if CFG.raw_itl:
        tpc = rec["tokens_per_chunk"]
        for i, s in enumerate(samples):
            W["itl_samples"].row({
                "ts": rec["ts_end"], "ms": rec["ms_end"], "request_id": rec["request_id"],
                "source": rec["source"],
                "token_index": int(round((i + 1) * tpc)) if tpc else i + 1,
                "chunk_seq": i + 1,
                "itl_ms": r2(rec["itl"][i]) if i < len(rec["itl"]) else None,
                "tokens_in_chunk": r2(tpc) if tpc else 1,
                "phase": "decode",
            })
    MIN["requests"] += 1
    if rec["itl"]:
        MIN["itl"].extend(rec["itl"])
    if rec["queue_ms"] is not None:
        MIN["queue"].append(rec["queue_ms"])
    if rec["ttft_ms"] is not None:
        MIN["ttft"].append(rec["ttft_ms"])
    MIN["prompt_tokens"] += rec["prompt_tokens"] or 0
    MIN["output_tokens"] += rec["output_tokens"] or 0
    if rec["prompt_tok_s"]:
        MIN["prompt_tok_s"].append(rec["prompt_tok_s"])
    if rec["decode_tok_s"]:
        MIN["decode_tok_s"].append(rec["decode_tok_s"])
    if rec["hit_rate"] is not None:
        MIN["hit_rate"].append(rec["hit_rate"])


def build_record(rid, source, endpoint, stream, status, t_start, t_end, timings, usage,
                 itl, samples, chunks, content_chunks, error):
    n = len(itl)
    hist = {}
    for v in itl:
        hist[int(v // CFG.hist_bucket_ms * CFG.hist_bucket_ms)] = hist.get(int(v // CFG.hist_bucket_ms * CFG.hist_bucket_ms), 0) + 1
    prompt_ms = num(timings.get("prompt_ms")) if timings else None
    decode_ms = num(timings.get("predicted_ms")) if timings else None
    hit_rate = None
    if timings:
        cn = num(timings.get("cache_n"))
        ptot = num((usage or {}).get("prompt_tokens")) or num(timings.get("prompt_n"))
        if cn is not None and ptot:
            hit_rate = 100.0 * cn / ptot
    out_tok = usage.get("completion_tokens") if usage else None
    prompt_tok = usage.get("prompt_tokens") if usage else None
    wall_ms = (t_end - t_start) * 1000.0
    queue_ms = None
    if prompt_ms is not None and decode_ms is not None:
        queue_ms = wall_ms - prompt_ms - decode_ms
    ts_s, ms_s = stamp(t_start)
    ts_e, ms_e = stamp(t_end)
    rec = {
        "request_id": rid, "source": source, "endpoint": endpoint, "stream": 1 if stream else 0,
        "http_status": status,
        "ts_start": ts_s, "ms_start": ms_s, "ts_end": ts_e, "ms_end": ms_e,
        "wall_ms": r2(wall_ms), "queue_ms": r2(queue_ms),
        "ttft_ms": r2((samples[0]["t"] - t_start) * 1000.0) if samples else None,
        "engine_prompt_ms": r2(prompt_ms), "engine_decode_ms": r2(decode_ms),
        "engine_itl_mean_ms": r2(decode_ms / out_tok) if decode_ms and out_tok else None,
        "prompt_tokens": prompt_tok, "prompt_read": timings.get("prompt_n") if timings else None,
        "reused": timings.get("cache_n") if timings else None, "output_tokens": out_tok,
        "hit_rate": r2(hit_rate),
        "decode_tok_s": r2(num(timings.get("predicted_per_second"))) if timings else None,
        "prompt_tok_s": r2(num(timings.get("prompt_per_second"))) if timings else None,
        "drafts_offered": timings.get("draft_n") if timings else None,
        "drafts_accepted": timings.get("draft_n_accepted") if timings else None,
        "accept_rate": r2(timings.get("draft_n_accepted") / timings.get("draft_n")) if timings and timings.get("draft_n") else None,
        "finish": (usage or {}).get("finish"),
        "itl_n": n,
        "itl_mean_ms": r2(sum(itl) / n) if n else None,
        "itl_p50_ms": r2(pct(itl, 0.5)), "itl_p90_ms": r2(pct(itl, 0.9)),
        "itl_p95_ms": r2(pct(itl, 0.95)), "itl_p99_ms": r2(pct(itl, 0.99)),
        "itl_max_ms": r2(max(itl)) if n else None, "itl_min_ms": r2(min(itl)) if n else None,
        "itl_std_ms": r2((sum((x - sum(itl) / n) ** 2 for x in itl) / n) ** 0.5) if n > 1 else None,
        "chunks": chunks, "tokens_per_chunk": r2(out_tok / content_chunks) if content_chunks and out_tok else None,
        "queued_at_start": STATE["queued_at_start"], "error": error,
        "itl": itl,
    }
    return rec, hist


HOP_BY_HOP = {"transfer-encoding", "connection", "content-length", "keep-alive", "proxy-connection"}


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if CFG.verbose:
            sys.stderr.write("proxy: " + (fmt % args) + "\n")

    def do_GET(self):
        self._forward()

    def do_POST(self):
        self._forward()

    def _forward(self):
        body = b""
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            body = self.rfile.read(n)
        source = self.headers.get("X-Monitor-Source") or "proxy"
        t_start = time.time()
        hdrs = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
        hdrs["Host"] = "%s:%d" % (CFG.upstream_host, CFG.upstream_port)

        try:
            conn = http.client.HTTPConnection(CFG.upstream_host, CFG.upstream_port, timeout=CFG.timeout)
            conn.request(self.command, self.path, body, hdrs)
            resp = conn.getresponse()
        except Exception as e:
            record_error(t_start, source, self.path, str(e))
            return

        status = resp.status
        ctype = resp.getheader("Content-Type") or ""
        stream = "text/event-stream" in ctype
        rid = None
        timings = None
        usage = None
        itl = []
        samples = []
        chunks = 0
        content_chunks = 0
        error = ""

        with LOCK:
            STATE["in_flight"] += 1

        try:
            if stream:
                self.protocol_version = "HTTP/1.0"
                self.close_connection = True
                self.send_response(status)
                for k, v in resp.getheaders():
                    if k.lower() not in HOP_BY_HOP:
                        self.send_header(k, v)
                self.end_headers()
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    now = time.time()
                    if line.startswith(b"data: "):
                        payload = line[6:].strip()
                        if payload != b"[DONE]":
                            try:
                                obj = json.loads(payload.decode("utf-8"))
                            except Exception:
                                obj = None
                            if obj:
                                chunks += 1
                                if obj.get("id") and rid is None:
                                    rid = obj["id"]
                                if obj.get("usage"):
                                    usage = obj["usage"]
                                if obj.get("timings"):
                                    timings = obj["timings"]
                                ch = obj.get("choices") or []
                                txt = ""
                                if ch:
                                    txt = (ch[0].get("delta") or {}).get("content") or ""
                                if txt:
                                    content_chunks += 1
                                    if samples:
                                        itl.append((now - samples[-1]["t"]) * 1000.0)
                                    samples.append({"t": now, "chars": len(txt)})
                                fr = (ch[0].get("finish_reason") if ch else None)
                                if fr:
                                    usage = usage or {}
                                    usage["finish"] = fr
                    self.wfile.write(line)
                    self.wfile.flush()
            else:
                data = resp.read()
                try:
                    obj = json.loads(data.decode("utf-8"))
                except Exception:
                    obj = None
                if obj:
                    rid = obj.get("id")
                    usage = obj.get("usage")
                    timings = obj.get("timings")
                    if usage and usage.get("completion_tokens"):
                        content_chunks = usage["completion_tokens"]
                self.send_response(status)
                for k, v in resp.getheaders():
                    if k.lower() not in HOP_BY_HOP:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except Exception as e:
            error = str(e)
        finally:
            with LOCK:
                STATE["in_flight"] -= 1
            conn.close()

        t_end = time.time()
        if rid is None:
            with LOCK:
                STATE["req_seq"] += 1
                rid = "req-%d" % STATE["req_seq"]
        for i, s in enumerate(samples):
            s["index"] = i
        rec, hist = build_record(rid, source, self.path, stream, status, t_start, t_end,
                                 timings, usage, itl, samples, chunks, content_chunks, error)
        record_request(rec, samples, hist)

    def _close(self):
        try:
            self.wfile.close()
        except Exception:
            pass


def record_error(t_start, source, path, error):
    ts, ms = stamp(t_start)
    W["requests"].row({"request_id": "err-%d" % STATE["req_seq"], "source": source, "endpoint": path,
                       "stream": "", "http_status": "", "ts_start": ts, "ms_start": ms,
                       "ts_end": ts, "ms_end": ms, "error": error})


# ---------------------------------------------------------------- probe

def probe_loop():
    prompt = "Count from 1 to 24, separated by spaces."
    while not STOP.is_set():
        if not CFG.probe_busy and STATE["in_flight"] > 0:
            STOP.wait(CFG.probe_interval)
            continue
        body = json.dumps({
            "model": CFG.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": CFG.probe_max_tokens,
            "temperature": 0,
            "seed": 42,
            "reasoning_effort": "none",
            "stream": True,
        }).encode("utf-8")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", CFG.listen_port, timeout=CFG.timeout)
            conn.request("POST", "/v1/chat/completions", body,
                         {"Content-Type": "application/json", "X-Monitor-Source": "probe"})
            resp = conn.getresponse()
            while resp.read():
                pass
            conn.close()
        except Exception as e:
            sys.stderr.write("probe: %s\n" % e)
        STOP.wait(CFG.probe_interval)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Strata monitor: ITL / queue / KV / power / clock-throttle")
    ap.add_argument("--out", default=r"<WINDOWS_USER_PROFILE>\Desktop\token-bit")
    ap.add_argument("--upstream-host", default="127.0.0.1")
    ap.add_argument("--upstream-port", type=int, default=8091)
    ap.add_argument("--listen-port", type=int, default=8093)
    ap.add_argument("--model", default="qwen3.8-flash-next-IQ2_XS")
    ap.add_argument("--interval", type=float, default=1.0, help="hardware/KV/power sampling period in seconds")
    ap.add_argument("--probe-interval", type=float, default=15.0, help="probe period in seconds (0 disables)")
    ap.add_argument("--probe-max-tokens", type=int, default=32)
    ap.add_argument("--probe-busy", action="store_true", help="also probe while a request is in flight")
    ap.add_argument("--no-proxy", action="store_true")
    ap.add_argument("--no-probe", action="store_true")
    ap.add_argument("--no-raw-itl", action="store_true")
    ap.add_argument("--raw-itl", action="store_true", default=True)
    ap.add_argument("--hist-bucket-ms", type=int, default=5)
    ap.add_argument("--no-rotate", action="store_true", help="keep single CSV files instead of daily rotation")
    ap.add_argument("--cpu-tdp-w", type=float, default=145.0)
    ap.add_argument("--cpu-idle-w", type=float, default=30.0)
    ap.add_argument("--baseline-w", type=float, default=45.0, help="board/RAM/storage/fans estimate")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--verbose", action="store_true")
    CFG = ap.parse_args()
    if CFG.no_raw_itl:
        CFG.raw_itl = False
    CFG.rotate_daily = not CFG.no_rotate
    globals()["CFG"] = CFG

    os.makedirs(CFG.out, exist_ok=True)
    open_all()
    reset_minute(time.time())

    server = None
    if not CFG.no_proxy:
        server = ThreadingHTTPServer(("127.0.0.1", CFG.listen_port), ProxyHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()

    threading.Thread(target=sampler_loop, daemon=True).start()
    threading.Thread(target=metrics_loop, daemon=True).start()
    if not CFG.no_probe and CFG.probe_interval > 0:
        threading.Thread(target=probe_loop, daemon=True).start()

    print("monitoring -> %s" % CFG.out)
    print("upstream http://%s:%d  proxy http://127.0.0.1:%d" % (CFG.upstream_host, CFG.upstream_port, CFG.listen_port))
    print("power: GPU measured, CPU estimate (TDP %s W, idle %s W), baseline %s W" %
          (CFG.cpu_tdp_w, CFG.cpu_idle_w, CFG.baseline_w))
    try:
        while not STOP.is_set():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    STOP.set()
    if server:
        server.shutdown()
    for w in W.values():
        w.close()


if __name__ == "__main__":
    main()

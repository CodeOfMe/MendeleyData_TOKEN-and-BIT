#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
token-bit live dashboard - real-time terminal view over the monitor CSVs.

Tails the same CSVs monitor.py writes (11.8.new.A, merged with the root dir).
It only reads files; the monitor/watchdog processes are never touched.

Usage:
  python dashboard.py                 # live, refresh every second
  python dashboard.py --window 10     # rolling stats window in minutes
  python dashboard.py --refresh 2     # slower refresh
  python dashboard.py --once          # single frame, for scripts/logs
"""

import argparse
import csv
import os
import sys
import time
from collections import deque

from monitor import SCHEMA

DIR = os.path.dirname(os.path.abspath(__file__))
SUB = "11.8.new.A"

OLD_KV_FIELDS = [f for f in SCHEMA["kv_1s"] if f != "metrics_age_s"]
HEADER_SETS = {
    "hardware_1s": [SCHEMA["hardware_1s"]],
    "power_1s": [SCHEMA["power_1s"]],
    "kv_1s": [SCHEMA["kv_1s"], OLD_KV_FIELDS],
    "requests": [SCHEMA["requests"]],
    "itl_samples": [SCHEMA["itl_samples"]],
}
TAIL_CAPS = {"hardware_1s": 400 * 1024, "power_1s": 300 * 1024,
             "kv_1s": 300 * 1024, "requests": 400 * 1024,
             "itl_samples": 4 * 1024 * 1024}

GREEN = "\x1b[92m"
YELLOW = "\x1b[93m"
RED = "\x1b[91m"
CYAN = "\x1b[96m"
DIM = "\x1b[2m"
BOLD = "\x1b[1m"
RESET = "\x1b[0m"

SPARK_BARS = "\u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"
_console_enc = (sys.stdout.encoding or "ascii").upper().replace("UTF-8", "UTF8").replace("CP65001", "UTF8")
SPARK = SPARK_BARS if "UTF8" in _console_enc else " .:-=+*#@"


def enable_vt():
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            mode = ctypes.c_uint32()
            h = k.GetStdHandle(-11)
            if k.GetConsoleMode(h, ctypes.byref(mode)) and \
                    k.SetConsoleMode(h, mode.value | 0x0004):
                return True
        except Exception:
            pass
    return False


def safe(s):
    try:
        sys.stdout.write(s + "\n")
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "ascii"
        sys.stdout.write(s.encode(enc, "replace").decode(enc) + "\n")


def num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def rate(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def fmt(v, nd=1, suffix=""):
    if v is None:
        return "-"
    return ("%." + str(nd) + "f") % v + suffix


class CsvModel:
    """Incrementally tail one logical CSV (picks the freshest daily file)."""

    def __init__(self, name):
        self.name = name
        self.fields = HEADER_SETS[name]
        self.rest = b""
        self.path = None
        self.pos = 0
        self.rows = deque()

    def pick(self):
        today = time.strftime("%Y-%m-%d")
        cands = [os.path.join(DIR, SUB, "%s_%s.csv" % (self.name, today)),
                 os.path.join(DIR, "%s_%s.csv" % (self.name, today)),
                 os.path.join(DIR, SUB, self.name + ".csv"),
                 os.path.join(DIR, self.name + ".csv")]
        cands = [p for p in cands if os.path.exists(p)]
        return max(cands, key=os.path.getmtime) if cands else None

    def update(self):
        path = self.pick()
        if path is None:
            return
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        if path != self.path or self.pos > size:
            # new file (daily rotation) or truncation -> re-seed with a tail chunk
            self.path = path
            self.pos = max(0, size - TAIL_CAPS[self.name])
            self.rest = b""
        if size == self.pos:
            return
        try:
            with open(path, "rb") as f:
                f.seek(self.pos)
                chunk = f.read()
        except OSError:
            return
        buf = self.rest + chunk
        lines = buf.split(b"\n")
        self.rest = lines.pop()
        for ln in lines:
            ln = ln.rstrip(b"\r")
            if not ln:
                continue
            row = self.parse(ln)
            if row:
                self.rows.append(row)
        self.pos = size

    def parse(self, ln):
        vals = next(csv.reader([ln.decode("utf-8", "replace")]), None)
        if not vals or vals[0] in ("ts", "request_id", "minute"):
            return None  # a CSV header line, not data
        for cand in self.fields:
            if len(vals) == len(cand):
                return dict(zip(cand, vals))
        return None

    def prune(self, since, col="ts"):
        while self.rows and str(self.rows[0].get(col, "")) < since:
            self.rows.popleft()


class Dashboard:
    def __init__(self, window_min, refresh):
        self.window = window_min * 60.0
        self.refresh = refresh
        self.m = {n: CsvModel(n) for n in HEADER_SETS}

    def frame_lines(self, now):
        since = time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(now - self.window))
        self._refresh(since)
        hw = list(self.m["hardware_1s"].rows)
        pw = [r for r in self.m["power_1s"].rows if r.get("ts", "") >= since]
        kv = [r for r in self.m["kv_1s"].rows if r.get("ts", "") >= since]
        reqs = list(self.m["requests"].rows)
        itl_rows = list(self.m["itl_samples"].rows)
        L = [self._header(now)]
        L.extend(self._kv_section(kv))
        L.extend(self._gpu_section(hw))
        L.extend(self._power_section(pw))
        L.extend(self._itl_section(itl_rows))
        L.extend(self._req_section(reqs))
        L.append(f"{DIM}--- rows in window: hw={len(hw)} pw={len(pw)} kv={len(kv)} "
                 f"req={len(reqs)} itl={len(itl_rows)}{RESET}")
        return L

    def _refresh(self, since):
        for name, model in self.m.items():
            model.update()
            model.prune(since, "ts_start" if name == "requests" else "ts")

    def _header(self, now):
        tstr = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        return f"{BOLD}=== token-bit LIVE  {RESET}{BOLD}{tstr}{RESET}{DIM}  " \
               f"window {self.window / 60.0:.0f}m  refresh {self.refresh:.0f}s{RESET}"

    def _kv_section(self, kv):
        out = []
        live = kv[-1] if kv else {}
        st = live.get("live_state") or "-"
        col = GREEN if st in ("idle", "-") else (CYAN if st == "generating" else YELLOW)
        nerr = sum(1 for r in kv if r.get("error"))
        err_tag = f" {RED}[metrics_err x{nerr}]{RESET}" if nerr else ""
        age = num(live.get("metrics_age_s"))
        queued = live.get("live_queued", "-") or "-"
        phase = live.get("live_phase", "-") or "-"
        read = live.get("live_prompt_read", "-") or "-"
        ptot = live.get("live_prompt_total", "-") or "-"
        gen = live.get("live_generated", "-") or "-"
        gmax = live.get("live_max_tokens", "-") or "-"
        out.append(f"{BOLD}KV {RESET}state={col}{st}{RESET} queued={queued} phase={phase} "
                   f"read={read} gen={gen}/{gmax} tok_s={fmt(num(live.get('live_tok_s')), 1)} "
                   f"metrics_age={fmt(age, 2)}s{err_tag}")
        out.append(f"{BOLD}KV {RESET}kv={live.get('kv_kv', '-') or '-'} "
                   f"resident={live.get('kv_resident', '-') or '-'}MiB "
                   f"expert={live.get('expert_cache_mib', '-') or '-'}/{live.get('expert_cache_primary_mib', '-') or '-'} "
                   f"arena={live.get('arena_mib', '-') or '-'} vram_free={live.get('vram_free_mib', '-') or '-'} "
                   f"conv={live.get('conv_cache_mib', '-') or '-'}MiB parked={live.get('conv_parked', '-') or '-'} "
                   f"evict={live.get('conv_evictions', '-') or '-'}")
        return out

    def _gpu_section(self, hw):
        now = {}
        thr = {}
        ng = {}
        for r in hw:
            gi = int(num(r["gpu_index"]) or 0)
            now[gi] = r
            ng[gi] = ng.get(gi, 0) + 1
            if r.get("throttle_active") == "1":
                thr[gi] = thr.get(gi, 1 - 1) + 1
        parts = []
        for gi in sorted(now):
            g = now[gi]
            gname = (g.get("gpu_name", "") or "").replace("Tesla ", "")
            tc = num(g.get("temp_c"))
            pct = 100.0 * thr.get(gi, 0) / max(1, ng.get(gi, 1))
            tcol = RED if thr.get(gi) else GREEN
            parts.append(
                f"GPU{gi} {gname[:16]:<16} {fmt(num(g.get('sm_clock_mhz')), 0):>5}MHz "
                f"{fmt(num(g.get('power_w')), 1):>6}W util={fmt(num(g.get('util_gpu_pct')), 0):>4}% "
                f"{'t=' + fmt(tc, 1) if tc is not None else 't=-':>7} thr={tcol}{pct:.0f}%{RESET}")
        return [f"{BOLD}GPU{RESET} {'  |  '.join(parts)}" if parts else f"{BOLD}GPU{RESET} no data yet"]

    def _power_section(self, pw):
        last = pw[-1] if pw else {}
        mc = [num(r.get("machine_est_w")) for r in pw]
        mc = [v for v in mc if v is not None]
        spark = [num(r.get("gpu1_power_w")) for r in pw[-60:]]
        if any(v is not None for v in spark):
            vals = [v for v in spark if v is not None]
            lo, hi = min(vals), max(vals)
            span = (hi - lo) or 1.0
            bars = "".join(SPARK[int(((v if v is not None else lo) - lo) / span * 7.999)]
                           if v is not None else "\u00b7" for v in spark)
        else:
            bars = ""
        return [f"{BOLD}PWR{RESET} now={fmt(num(last.get('machine_est_w')), 1)}W "
                f"mean={fmt((sum(mc) / len(mc)) if mc else None, 1)}W "
                f"max={fmt(max(mc) if mc else None, 1)}W "
                f"(gpu0={fmt(num(last.get('gpu0_power_w')), 1)} gpu1={fmt(num(last.get('gpu1_power_w')), 1)} "
                f"cpu_est={fmt(num(last.get('cpu_est_w')), 1)} base={fmt(num(last.get('baseline_w')), 1)})  "
                f"{DIM}gpu1@60s {bars}{RESET}"]

    def _itl_section(self, itl_rows):
        out = []
        itl = [num(r["itl_ms"]) for r in itl_rows if r.get("itl_ms")]
        itl = [v for v in itl if v is not None]
        out.append(f"{BOLD}ITL{RESET} n={len(itl)} mean={fmt((sum(itl) / len(itl)) if itl else None, 2)}ms "
                   f"p50={fmt(rate(itl, .5), 2)} p90={fmt(rate(itl, .9), 2)} "
                   f"p95={fmt(rate(itl, .95), 2)} p99={fmt(rate(itl, .99), 2)} "
                   f"max={fmt(max(itl) if itl else None, 2)}ms")
        if itl:
            buckets = {}
            for v in itl:
                b = int(v // 5) * 5
                buckets[b] = buckets.get(b, 0) + 1
            total = float(len(itl))
            mx = max(buckets.values())
            segs = []
            for b, c in sorted(buckets.items())[:8]:
                nbar = int(12 * c / mx + 0.5) or 1
                col = GREEN if b < 10 else (YELLOW if b < 30 else RED)
                segs.append(f"{col}{str(b) + '-' + str(b + 5):>10} {100.0 * c / total:4.0f}% {'#' * nbar}{RESET}")
            out.append(f"{BOLD}ITL{RESET} " + "  ".join(segs))
            if len(buckets) > 8:
                out.append(f"{DIM}  (+{len(buckets) - 8} buckets above 40ms){RESET}")
        return out

    def _req_section(self, reqs):
        out = [f"{BOLD}REQ{RESET} {'id':<10} {'src':<6} {'queue':>6} {'ttft':>6} "
               f"{'itl':>7} {'dec/s':>7} {'hit%':>5} {'in':>4} {'out':>4}  end"]
        for r in sorted(reqs, key=lambda x: x.get("ts_start", ""))[-6:]:
            rid = (r.get("request_id", "") or "")[-10:]
            q = num(r.get("queue_ms"))
            t = num(r.get("ttft_ms"))
            im = num(r.get("itl_mean_ms"))
            ds = num(r.get("decode_tok_s"))
            hr = num(r.get("hit_rate"))
            err = (r.get("error", "") or "").strip()
            mark = RED if err else (CYAN if r.get("source") == "probe" else "")
            mix = BOLD if mark else BOLD
            out.append(
                f"{mix}{mark} {rid:<10} {r.get('source', '-'):<6} "
                f"{fmt(q, 0, 'ms') if q is not None else '-':>6} "
                f"{fmt(t, 0, 'ms') if t is not None else '-':>6} "
                f"{fmt(im, 2) if im is not None else '-':>7} "
                f"{fmt(ds, 1) if ds is not None else '-':>7} "
                f"{fmt(hr, 1) if hr is not None else '-':>5} "
                f"{r.get('prompt_tokens', '-') or '-':>4} {r.get('output_tokens', '-') or '-':>4}  "
                f"{(r.get('ts_end', '') or '')[-8:]}{RESET}"
                + (f" {RED}{err}{RESET}" if err else ""))
        return out

    def draw(self, lines, first):
        if first or not VTOK:
            os.system("cls" if os.name == "nt" else "clear")
        else:
            sys.stdout.write("\x1b[H\x1b[0J")
        for ln in lines:
            safe(ln)
        sys.stdout.flush()

    def run(self, once=False):
        first = True
        while True:
            t = time.time()
            try:
                lines = self.frame_lines(t)
            except Exception as e:
                import traceback
                lines = [f"{RED}dashboard error: {e}{RESET}"] + \
                        traceback.format_exc().splitlines()[-4:]
            self.draw(lines, first)
            if once:
                return
            time.sleep(max(0.05, self.refresh - (time.time() - t)))
            first = False


VTOK = enable_vt()


def main():
    ap = argparse.ArgumentParser(description="token-bit live dashboard")
    ap.add_argument("--window", type=float, default=5.0, help="rolling window minutes (default 5)")
    ap.add_argument("--refresh", type=float, default=1.0, help="seconds between frames")
    ap.add_argument("--once", action="store_true", help="print one frame and exit")
    args = ap.parse_args()
    try:
        Dashboard(args.window, args.refresh).run(once=args.once)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

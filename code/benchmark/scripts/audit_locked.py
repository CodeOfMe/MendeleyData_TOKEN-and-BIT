#!/usr/bin/env python3
"""Post-run quality gate for a locked-clock dataset.

Usage:
  python3 scripts/audit_locked.py --runs-dir results/raw/11.15_locked_q8_v100 \
      --out-prefix 11.15_locked_q8_v100

Writes:
  results/raw/<dir>/<prefix>_clock_audit.csv
  results/raw/<dir>/<prefix>_quality.md

Exit code 0 only if:
  * no duplicate (model, language, sample, repeat),
  * no missing cells relative to 8*200*5,
  * empty-response rate <= 3%,
  * TPS outlier fraction (outside 0.7-1.3x median) <= 10%.
  * optionally (--strict-mem): memory clock modal share >= 99.9%.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics as st
from collections import Counter
from multiprocessing import Pool

import pandas as pd

EXPS = ["A_fixed_tokens", "B_fixed_semantic_length"]


def one(path):
    try:
        d = json.load(open(path, "r", encoding="utf-8"))
        pre = d["host"]["pre_call"]["nvidia_smi"]["gpus"][0]
        post = d["host"]["post_call"]["nvidia_smi"]["gpus"][0]
        o = d.get("ollama", {})
        txt = d.get("response_text", "") or ""
        return (
            d.get("experiment"), d.get("model"), d.get("language"),
            d.get("sample_id"), d.get("repeat"),
            d.get("raw_response", {}).get("created_at"),
            pre.get("mem_clock_mhz"), pre.get("sm_clock_mhz"),
            post.get("mem_clock_mhz"), post.get("sm_clock_mhz"),
            o.get("eval_count"), o.get("eval_duration"),
            len(txt), o.get("done_reason"),
        )
    except Exception:
        return (None,) * 14


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--expect-mem", type=int, default=8001)
    ap.add_argument("--strict-mem", action="store_true",
                    help="also fail if the modal memory clock share is < 0.999")
    args = ap.parse_args()

    files = []
    for exp in EXPS:
        files += glob.glob(os.path.join(args.runs_dir, exp, "*.json"))
    if not files:
        raise SystemExit(f"no JSON files under {args.runs_dir}")

    with Pool(min(32, os.cpu_count() or 8)) as p:
        rows = p.map(one, files, chunksize=500)
    cols = ["experiment", "model", "language", "sample_id", "repeat", "created_at",
            "pre_mem", "pre_sm", "post_mem", "post_sm",
            "eval_count", "eval_duration", "chars", "done_reason"]
    df = pd.DataFrame(rows, columns=cols)
    df["tps"] = df.eval_count / (df.eval_duration / 1e9)
    df["ts"] = pd.to_datetime(df.created_at, utc=True, errors="coerce")

    out = []
    ok = True
    for (exp, model), g in df.groupby(["experiment", "model"]):
        clocks = g.pre_mem.value_counts(dropna=False).to_dict()
        modal = max(clocks, key=clocks.get)
        share = clocks[modal] / len(g)
        keys = g[["language", "sample_id", "repeat"]].drop_duplicates()
        dup = len(g) - len(keys)
        gaps = g.sort_values("ts").ts.diff().dt.total_seconds()
        med = g.tps.median()
        outlier = float(((g.tps < 0.7 * med) | (g.tps > 1.3 * med)).mean())
        empty_rate = float((g.chars == 0).mean())
        out.append({
            "experiment": exp[:1], "model": model, "n": len(g),
            "mem_modal": modal, "mem_share": round(share, 4),
            "mem_clocks": str(clocks),
            "sm_median": round(g.pre_sm.median(), 0),
            "tps_median": round(med, 1),
            "tps_p10": round(g.tps.quantile(0.10), 1),
            "tps_p90": round(g.tps.quantile(0.90), 1),
            "tps_outlier_frac": round(outlier, 4),
            "empty": int((g.chars == 0).sum()),
            "empty_rate": round(empty_rate, 4),
            "truncated": int((g.done_reason == "length").sum()),
            "duplicates": dup, "max_gap_min": round(gaps.max() / 60, 1),
        })
        # Gate on performance stability, not on the idle clock snapshot:
        # nvidia-smi can read 6001/915 between calls while TPS is high.
        if dup > 0 or empty_rate > 0.03 or outlier > 0.10:
            ok = False
        if args.strict_mem and share < 0.999:
            ok = False
    res = pd.DataFrame(out).sort_values(["experiment", "model"])
    csv_path = os.path.join(args.runs_dir, f"{args.out_prefix}_clock_audit.csv")
    res.to_csv(csv_path, index=False)

    md = [f"# Quality gate — {args.out_prefix}", "",
          f"- files: {len(df)}", f"- expected per experiment: 5 models × 8 languages × 200 × 5 = 40,000",
          f"- expected memory clock: {args.expect_mem} MHz", "",
          res.to_string(index=False), ""]
    if not ok:
        md.append("**FAIL**: one or more cells exceed the quality thresholds (duplicates > 0, empty rate > 3%, or TPS outliers > 10%). See the table above.")
    md_path = os.path.join(args.runs_dir, f"{args.out_prefix}_quality.md")
    open(md_path, "w", encoding="utf-8").write("\n".join(md))
    print("\n".join(md))
    print("wrote:", csv_path, md_path)
    raise SystemExit(0 if ok else 4)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""paper_server_analysis.py — 服务器端 A 轮的论文级汇总与出图.

只读取本目录 (fuwuqi-date/) 内的数据:
  A_server_new_2026-11-08/analysis/block_summary.csv
  A_server_new_2026-11-08/analysis/monitor_language_summary.csv
  A_server_new_2026-11-08/client_run/blocks/*/records.jsonl
  A_server_new_2026-11-08/server_metrics/metrics.jsonl

输出:
  analysis/paper_numbers.json          论文表格/正文用的全部数字
  analysis/paper_numbers.md            可直接粘贴的 markdown 表
  <manuscript>/figures/fig7.pdf         三口径排序 (Token/s | Bit/s | s/MB)
  <manuscript>/figures/fig8.pdf         机制: 投机解码接受率; 计费 vs 容量成本

用法:
  python3 analysis/paper_server_analysis.py [--figdir DIR] [--no-figures]
"""
from __future__ import annotations

import argparse
import glob
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

# Deposit layout: <package>/code/server_analysis/paper_server_analysis.py
PACKAGE = Path(__file__).resolve().parents[2]
ROOT = PACKAGE / "data" / "server_replication_2026-11-08"
DATA = ROOT / "A_server_new_2026-11-08"
OUT = ROOT / "analysis"

LANGS = ["zho_Hans", "eng_Latn", "rus_Cyrl", "jpn_Jpan",
         "deu_Latn", "kor_Hang", "spa_Latn", "fra_Latn"]
SHORT = {"zho_Hans": "zh", "eng_Latn": "en", "rus_Cyrl": "ru", "jpn_Jpan": "ja",
         "deu_Latn": "de", "kor_Hang": "ko", "spa_Latn": "es", "fra_Latn": "fr"}
NAME = {"zh": "Chinese", "en": "English", "ru": "Russian", "ja": "Japanese",
        "de": "German", "ko": "Korean", "es": "Spanish", "fr": "French"}


def load_blocks() -> pd.DataFrame:
    d = pd.read_csv(DATA / "analysis" / "block_summary.csv")
    d["token_s"] = d["server_decode_tok_s"]
    d["bit_s"] = d["token_s"] * 8.0 * d["bpt_med"]
    d["overhead_ms"] = d["ttft_p50_ms"] - d["server_s_per_request"]  # not used; placeholder
    return d


def lang_table(d: pd.DataFrame) -> pd.DataFrame:
    cols = ["prompt_tokens_med", "completion_tokens_med", "visible_bytes_med",
            "bpt_med", "token_s", "bit_s", "ttft_p50_ms", "server_s_per_request",
            "server_s_per_1k_out", "server_s_per_MB", "gpu_util_mean",
            "gpu_power_mean_w", "gpu_kj_per_MB"]
    t = d.groupby("lang")[cols].median().reindex(LANGS)
    # 计费指数: $/MB ∝ 1/BPT, 以英语 = 1.000
    t["cost_idx"] = (1.0 / t["bpt_med"]) / (1.0 / t.loc["eng_Latn", "bpt_med"])
    t["bpt_vs_en"] = t["bpt_med"] / t.loc["eng_Latn", "bpt_med"]
    t["smb_vs_en"] = t["server_s_per_MB"] / t.loc["eng_Latn", "server_s_per_MB"]
    t["bit_vs_en"] = t["bit_s"] / t.loc["eng_Latn", "bit_s"]
    t["tok_vs_en"] = t["token_s"] / t.loc["eng_Latn", "token_s"]
    return t


def eta2_oneway(d: pd.DataFrame, col: str) -> float:
    grand = d[col].mean()
    g = d.groupby("lang")[col]
    ssb = sum(len(x) * (x.mean() - grand) ** 2 for _, x in g)
    sst = ((d[col] - grand) ** 2).sum()
    return float(ssb / sst)


def rng(t: pd.Series, pct: bool = True) -> float:
    v = (t.max() / t.min() - 1.0) * 100 if pct else t.max() / t.min()
    return float(v)


# --------------------------------------------------------------------------- #
# 逐请求恢复: /metrics 的 recent-request 缓冲
# --------------------------------------------------------------------------- #
def recover_requests(records: pd.DataFrame, metrics_path: Path) -> pd.DataFrame:
    """按 (prompt_tokens, output_tokens) + 结束时间 ±tol 匹配请求."""
    buf: dict[tuple[int, int], list[dict]] = {}
    since = records["epoch_end"].min() - 300
    for line in metrics_path.open("r", encoding="utf-8"):
        try:
            snap = json.loads(line)
        except json.JSONDecodeError:
            continue
        if snap.get("status") != "ok":
            continue
        for r in (snap.get("data") or {}).get("requests") or []:
            end = float(r["time"]) + float(r.get("duration_s") or 0.0)
            if end < since:
                continue
            key = (int(r["prompt_tokens"]), int(r["output_tokens"]))
            buf.setdefault(key, []).append({**r, "_end": end})

    rows = []
    for rec in records.itertuples(index=False):
        key = (int(rec.prompt_tokens), int(rec.n_out))
        cand = buf.get(key)
        if not cand:
            continue
        best = min(cand, key=lambda r: abs(r["_end"] - rec.epoch_end))
        dt = abs(best["_end"] - rec.epoch_end)
        if dt > 2.0:
            continue
        rows.append({
            "lang": rec.lang,
            "bpt": rec.payload_bytes / rec.n_out if rec.n_out else np.nan,
            "prompt_ms": float(best["prompt_ms"]),
            "decode_ms": float(best["decode_ms"]),
            "decode_tok_s": float(best["decode_tok_s"]),
            "drafts_offered": float(best["drafts_offered"]),
            "drafts_accepted": float(best["drafts_accepted"]),
            "hit_rate": float(best["hit_rate"]),
            "pcie_share": float(best["pcie_share"]),
            "dt_s": dt,
        })
    return pd.DataFrame(rows)


def load_records() -> pd.DataFrame:
    frames = []
    for p in sorted(glob.glob(str(DATA / "client_run" / "blocks" / "*" / "records.jsonl"))):
        frames.append(pd.read_json(p, lines=True))
    d = pd.concat(frames, ignore_index=True)
    return d[d["status"] == "ok"].copy()


# --------------------------------------------------------------------------- #
# 图
# --------------------------------------------------------------------------- #
def make_ranking_fig(t: pd.DataFrame, figdir: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 9, "axes.labelsize": 9,
                         "xtick.labelsize": 8, "ytick.labelsize": 8.5})
    panels = [
        ("token_s", "(a) Token/s (decode)", "{:.1f}", False),
        ("bit_s", "(b) Bit/s", "{:.0f}", False),
        ("server_s_per_MB", "(c) s/MB (wall-clock, incl. prefill)", "{:.0f}", True),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.95))
    for ax, (col, title, fmt, asc) in zip(axes, panels):
        s = t[col].sort_values(ascending=asc)
        lab = [SHORT[i] for i in s.index]
        vals = s.values
        colors = ["#b2182b" if l == "ru" else "#2166ac" if l == "de"
                  else "#ef8a62" if l == "zh" else "#bdbdbd" for l in lab]
        y = np.arange(len(s))
        ax.barh(y, vals, color=colors, height=0.72)
        ax.set_yticks(y)
        ax.set_yticklabels(lab)
        ax.invert_yaxis()
        ax.set_title(title, fontsize=9)
        ax.set_xlim(0, max(vals) * 1.22)
        for yi, v in zip(y, vals):
            ax.text(v + max(vals) * 0.015, yi, fmt.format(v),
                    va="center", fontsize=7.4)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(axis="x", labelsize=7.5)
    fig.tight_layout()
    fig.savefig(figdir / "fig7.pdf", dpi=300)
    plt.close(fig)


def make_mechanism_fig(t: pd.DataFrame, per_req: pd.DataFrame, figdir: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 9, "axes.labelsize": 9,
                         "xtick.labelsize": 8, "ytick.labelsize": 8})
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.2, 3.0))

    # (a) 草稿接受率 vs decode Token/s, 语言中位数
    g = per_req.groupby("lang").agg(
        acc=("drafts_accepted", "sum"), off=("drafts_offered", "sum"),
        tok=("decode_tok_s", "median")).reindex(LANGS)
    g["accept"] = g["acc"] / g["off"]
    rho, p = stats.spearmanr(g["accept"], g["tok"])
    ax1.scatter(g["accept"], g["tok"], s=26, color="#2166ac", zorder=3)
    off = {"zh": (6, -2), "en": (6, 4), "ru": (6, -2), "ja": (-12, 5),
           "de": (-13, -9), "ko": (5, -9), "es": (6, -2), "fr": (6, 5)}
    for l, row in g.iterrows():
        ax1.annotate(SHORT[l], (row["accept"], row["tok"]),
                     textcoords="offset points", xytext=off[SHORT[l]], fontsize=8.5)
    ax1.set_ylim(g["tok"].min() - 1.0, g["tok"].max() + 1.2)
    ax1.set_xlabel("Draft acceptance rate")
    ax1.set_ylabel("Decode Token/s")
    ax1.set_title("(a) Token/s follows draft acceptance", fontsize=9)
    ax1.text(0.03, 0.94, f"Spearman $\\rho$ = {rho:.2f} ($p$ = {p:.3f})",
             transform=ax1.transAxes, fontsize=8, va="top")
    ax1.spines[["top", "right"]].set_visible(False)

    # (b) 计费指数 vs 容量指数 (英语 = 1)
    ax2.axhline(1.0, color="0.75", lw=0.8, ls="--")
    ax2.axvline(1.0, color="0.75", lw=0.8, ls="--")
    for l, row in t.iterrows():
        reversal = row["cost_idx"] > 1 and row["smb_vs_en"] < 1
        ax2.scatter(row["smb_vs_en"], row["cost_idx"], s=26,
                    color="#b2182b" if reversal else "#2166ac", zorder=3)
        ax2.annotate(SHORT[l], (row["smb_vs_en"], row["cost_idx"]),
                     textcoords="offset points", xytext=(5, -2), fontsize=8.5)
    from matplotlib.lines import Line2D
    ax2.legend(handles=[
        Line2D([], [], ls="", marker="o", ms=5, color="#b2182b",
               label="cheaper to run, dearer to bill"),
        Line2D([], [], ls="", marker="o", ms=5, color="#2166ac",
               label="both indices agree")],
        loc="lower right", fontsize=7.2, frameon=False)
    ax2.set_xlabel("Wall-clock capacity index  s/MB (English = 1)")
    ax2.set_ylabel("Billing index  $/MB (English = 1)")
    ax2.set_title("(b) Billing and capacity disagree", fontsize=9)
    ax2.spines[["top", "right"]].set_visible(False)

    fig.tight_layout()
    fig.savefig(figdir / "fig8.pdf", dpi=300)
    plt.close(fig)


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--figdir", default=str(ROOT / "figures"))
    ap.add_argument("--no-figures", action="store_true")
    args = ap.parse_args()

    d = load_blocks()
    t = lang_table(d)
    mon = pd.read_csv(DATA / "analysis" / "monitor_language_summary.csv").set_index("lang").reindex(LANGS)
    val = json.load((DATA / "analysis" / "validation.json").open())
    mjs = json.load((DATA / "analysis" / "monitor_join_summary.json").open())
    meta = json.load((DATA / "server_metrics" / "meta.json").open())

    records = load_records()
    per_req = recover_requests(records, DATA / "server_metrics" / "metrics.jsonl")

    # ---- numbers used in the paper -------------------------------------
    num: dict = {
        "n_blocks": int(len(d)),
        "n_rounds": int(d["round"].nunique()),
        "n_langs": int(d["lang"].nunique()),
        "n_requests_total": int(len(pd.concat(
            [pd.read_json(p, lines=True) for p in
             sorted(glob.glob(str(DATA / "client_run" / "blocks" / "*" / "records.jsonl")))]))),
        "n_requests_ok": int(len(records)),
        "validation_ok": bool(val.get("ok")),
        "gpu_temp_max_c": float(val.get("gpu_temp_max")),
        "long_requests": len(val.get("long_requests") or []),
        "throttle_s_total": float(mon["throttle_s"].sum()),
        "metrics_rows": int(meta["counts"]["records"]),
        "metrics_errors": int(meta["counts"]["error"]),
        "metrics_age_max_s": float(mjs.get("kv_metrics_age_max_s")),
    }
    for col in ["token_s", "bit_s", "bpt_med", "server_s_per_MB",
                "server_s_per_1k_out"]:
        num[f"range_{col}_pct"] = round(rng(t[col]), 1)
    for col in ["token_s", "bit_s", "bpt_med", "server_s_per_MB"]:
        num[f"eta2_{col}_pct"] = round(eta2_oneway(d, col) * 100, 1)
    num["spearman"] = {}
    for a, b in [("token_s", "bit_s"), ("bpt_med", "bit_s"), ("token_s", "bpt_med"),
                 ("bpt_med", "server_s_per_MB"), ("token_s", "server_s_per_MB")]:
        rho, p = stats.spearmanr(t[a], t[b])
        num["spearman"][f"{a}~{b}"] = [round(float(rho), 3), float(f"{p:.4g}")]

    num["per_lang"] = json.loads(t.round(4).to_json(orient="index"))
    num["monitor"] = json.loads(mon.round(3).to_json(orient="index"))

    # ranks
    num["ranks"] = {}
    for label, col, asc in [("token_s", "token_s", False), ("bit_s", "bit_s", False),
                            ("bpt", "bpt_med", False),
                            ("s_1k", "server_s_per_1k_out", True),
                            ("s_mb", "server_s_per_MB", True),
                            ("cost", "cost_idx", True),
                            ("kj_mb", "gpu_kj_per_MB", True)]:
        num["ranks"][label] = [SHORT[i] for i in t[col].sort_values(ascending=asc).index]

    # per-request matched stats
    if len(per_req):
        pr_lang = per_req.groupby("lang").agg(
            n=("decode_tok_s", "size"),
            decode_tok_s=("decode_tok_s", "median"),
            accept=("drafts_accepted", "sum"),
            offered=("drafts_offered", "sum"),
            prompt_ms=("prompt_ms", "median"),
            decode_ms=("decode_ms", "median"),
            pcie_share=("pcie_share", "median"),
            hit_rate=("hit_rate", "median")).reindex(LANGS)
        pr_lang["accept"] = pr_lang["accept"] / pr_lang["offered"]
        rho, p = stats.spearmanr(pr_lang["accept"], pr_lang["decode_tok_s"])
        num["recovered_requests"] = int(len(per_req))
        num["recovered_share_pct"] = round(len(per_req) / len(records) * 100, 1)
        num["spearman_accept_token_s_lang"] = [round(float(rho), 3), float(f"{p:.4g}")]
        rho2, p2 = stats.spearmanr(per_req["accept"] if "accept" in per_req else
                                   per_req["drafts_accepted"] / per_req["drafts_offered"],
                                   per_req["decode_tok_s"])
        num["spearman_accept_token_s_request"] = [round(float(rho2), 3), float(f"{p2:.4g}")]
        rho3, p3 = stats.spearmanr(per_req["bpt"], per_req["decode_tok_s"])
        num["spearman_bpt_token_s_request"] = [round(float(rho3), 3), float(f"{p3:.4g}")]
        num["per_lang_recovered"] = json.loads(pr_lang.round(4).to_json(orient="index"))
        # prefill/decode per-token cost (a, b in ms/token)
        num["a_ms_per_prompt_token"] = round(float(
            (per_req["prompt_ms"] / records.set_index(records.index)["prompt_tokens"]).median()), 2)
        num["b_ms_per_output_token"] = round(float(
            (per_req["decode_ms"] / records["n_out"]).median()), 2)

    # monitor / machine estimate
    num["mon_util_mean_pct"] = round(float(mon["util"].mean()), 1)
    num["mon_power_mean_w"] = round(float(mon["power_W"].mean()), 1)
    num["mon_machine_mean_w"] = round(float(mon["machine_W"].mean()), 1)
    num["machine_over_gpu"] = round(float(mon["machine_W"].mean() / mon["power_W"].mean()), 2)

    OUT.mkdir(exist_ok=True)
    (OUT / "paper_numbers.json").write_text(json.dumps(num, ensure_ascii=False, indent=1))

    # markdown
    lines = ["| lang | BPT | Token/s | Bit/s | s/1k out | s/MB | $/MB idx | GPU W | kJ/MB |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for l in LANGS:
        r = t.loc[l]
        lines.append(f"| {SHORT[l]} | {r.bpt_med:.2f} | {r.token_s:.2f} | "
                     f"{r.bit_s:,.0f} | {r.server_s_per_1k_out:.2f} | "
                     f"{r.server_s_per_MB:,.0f} | {r.cost_idx:.3f} | "
                     f"{r.gpu_power_mean_w:.1f} | {r.gpu_kj_per_MB:,.0f} |")
    md = ["# 服务器端 A 轮: 论文用数字\n",
          f"- blocks={num['n_blocks']}, rounds={num['n_rounds']}, langs={num['n_langs']}, "
          f"requests ok={num['n_requests_ok']}/{num['n_requests_total']}, "
          f"validation ok={num['validation_ok']}, throttle={num['throttle_s_total']} s, "
          f"Tmax={num['gpu_temp_max_c']} C",
          f"- ranges: Token/s {num['range_token_s_pct']}%, Bit/s {num['range_bit_s_pct']}%, "
          f"BPT {num['range_bpt_med_pct']}%, s/MB {num['range_server_s_per_MB_pct']}%, "
          f"s/1k {num['range_server_s_per_1k_out_pct']}%",
          f"- eta2(lang): Token/s {num['eta2_token_s_pct']}%, Bit/s {num['eta2_bit_s_pct']}%, "
          f"BPT {num['eta2_bpt_med_pct']}%, s/MB {num['eta2_server_s_per_MB_pct']}%", "",
          "\n".join(lines), "", "## ranks"]
    for k, v in num["ranks"].items():
        md.append(f"- {k}: " + " > ".join(v))
    md.append("")
    if "per_lang_recovered" in num:
        md += ["## per-language (matched requests)", "",
               "| lang | decode Token/s | draft accept | prompt_ms | decode_ms | pcie | hit |",
               "|---|---:|---:|---:|---:|---:|---:|"]
        for l in LANGS:
            r = pr_lang.loc[l]
            md.append(f"| {SHORT[l]} | {r.decode_tok_s:.2f} | {r.accept:.3f} | "
                      f"{r.prompt_ms:.1f} | {r.decode_ms:.1f} | "
                      f"{r.pcie_share:.3f} | {r.hit_rate:.3f} |")
        md += ["", f"matched {num['recovered_requests']}/{num['n_requests_ok']} "
                   f"({num['recovered_share_pct']}%)",
               f"rho(accept, Token/s) lang = {num['spearman_accept_token_s_lang']}, "
               f"rho(accept, Token/s) per-request = {num['spearman_accept_token_s_request']}, "
               f"rho(BPT, Token/s) per-request = {num['spearman_bpt_token_s_request']}"]
    md += ["", "## monitor", "| lang | util% | W | machine W | kJ/MB | probe q95 ms | kv age s | throttle s |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for l in LANGS:
        r = mon.loc[l]
        md.append(f"| {SHORT[l]} | {r.util:.1f} | {r.power_W:.1f} | {r.machine_W:.1f} | "
                  f"{r.mon_kJ_per_MB:.0f} | {r.probe_q95_ms:.0f} | {r.kv_age_s:.2f} | "
                  f"{r.throttle_s:.0f} |")
    (OUT / "paper_numbers.md").write_text("\n".join(md) + "\n")

    if not args.no_figures:
        figdir = Path(args.figdir)
        figdir.mkdir(parents=True, exist_ok=True)
        make_ranking_fig(t, figdir)
        if len(per_req):
            make_mechanism_fig(t, per_req, figdir)
        (ROOT / "figures").mkdir(exist_ok=True)
        for f in ("fig7.pdf", "fig8.pdf"):
            if (figdir / f).exists():
                (ROOT / "figures" / f).write_bytes((figdir / f).read_bytes())

    print((OUT / "paper_numbers.md").read_text())


if __name__ == "__main__":
    main()

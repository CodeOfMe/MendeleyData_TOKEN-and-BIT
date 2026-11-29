#!/usr/bin/env python3
"""Regenerate the two five-metric radar charts for the paper.

  * Fig. 2 (Experiment A) -> fig3.pdf
  * Fig. 5 (Experiment B) -> fig6.pdf

Compared with the previous hand-made figures:
  * the Bytes/Token axis is replaced by Bit/Token (x8);
  * the axis maximum labels sit outside the outer circle, on a white patch,
    so they no longer collide with the ring or the spokes.

Drawn in Cartesian coordinates so the circle cannot be clipped by a
rectangular polar-axes bbox.  The canvas keeps the original 7.72 x 5.42 in
aspect, so the figure still fits the manuscript column at textwidth.

Run from the benchmark directory:
  python3 scripts/plot_paper_radar.py
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

MODELS = [
    ("granite4:350m-h", "granite4-350m-h", "#d62728", "o", 5.5),
    ("LiquidAI/lfm2.5-350m:latest", "LFM2.5-350m", "#17becf", "s", 5.5),
    ("qwen3:0.6b-q8", "qwen3-0.6b", "#6a5acd", "^", 5.5),
    ("qwen3.5:0.8b", "qwen3.5-0.8b", "#e6b800", "D", 5.5),
    ("llama3.2:1b", "llama3.2-1b", "#e377c2", "*", 10.0),
]
METRICS = ["token_per_second", "bit_per_second", "bits_per_token", "eval_count", "char_count"]
AXIS_LABELS = ["Token/s", "Bit/s", "Bit/Token", "Generated tokens", "Characters"]
ANGLES_DEG = [90, 18, -54, -126, 162]

FIGURES = [
    ("A", "A_fixed_tokens", "run", "fig3.pdf"),
    ("B", "B_fixed_semantic_length", "cell", "fig6.pdf"),
]


def fmt(value: float, idx: int) -> str:
    if idx == 1:
        return f"{value:,.0f}"
    if idx == 2:
        return f"{value:.2f}"
    return f"{value:.0f}"


def aggregate(df: pd.DataFrame, experiment: str, basis: str) -> pd.DataFrame:
    d = df[df["experiment"] == experiment]
    if basis == "cell":
        d = (
            d.groupby(["model", "language"])[METRICS]
            .mean()
            .reset_index()
        )
    return d.groupby("model")[METRICS].mean()


def make_figure(table: pd.DataFrame, out_path: Path) -> None:
    values = np.array([[table.loc[key, k] for k in METRICS] for key, *_ in MODELS])
    maxima = values.max(axis=0)
    norm = values / maxima
    angles = np.deg2rad(ANGLES_DEG)
    cos, sin = np.cos(angles), np.sin(angles)

    fig = plt.figure(figsize=(7.72, 5.42), facecolor="white")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(-1.60, 1.60)
    ax.set_ylim(-1.70, 1.50)
    ax.axis("off")

    for r in (0.2, 0.4, 0.6, 0.8):
        ax.add_patch(plt.Circle((0, 0), r, fill=False, edgecolor="0.86",
                                linewidth=0.8, zorder=1))
    ax.add_patch(plt.Circle((0, 0), 1.0, fill=False, edgecolor="black",
                            linewidth=1.0, zorder=2))
    for c, s in zip(cos, sin):
        ax.plot([0, c], [0, s], color="0.86", linewidth=0.8, zorder=1)

    handles = []
    for i, (key, label, color, marker, msize) in enumerate(MODELS):
        x = np.append(norm[i] * cos, norm[i, 0] * cos[0])
        y = np.append(norm[i] * sin, norm[i, 0] * sin[0])
        (line,) = ax.plot(
            x, y,
            color=color, marker=marker, markersize=msize,
            linewidth=1.8, label=label, zorder=3, clip_on=False,
        )
        handles.append(line)

    for c, s, lab in zip(cos, sin, AXIS_LABELS):
        ha = "center" if abs(c) < 0.15 else ("left" if c > 0 else "right")
        va = "center" if abs(s) < 0.15 else ("bottom" if s > 0 else "top")
        ax.text(1.30 * c, 1.30 * s, lab, ha=ha, va=va,
                fontsize=14, clip_on=False)

    for i, (c, s) in enumerate(zip(cos, sin)):
        ax.text(
            1.085 * c, 1.085 * s, fmt(maxima[i], i),
            ha="center", va="center", fontsize=10, clip_on=False, zorder=5,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white",
                      edgecolor="none", alpha=0.95),
        )

    fig.legend(
        handles,
        [m[1] for m in MODELS],
        loc="lower center",
        bbox_to_anchor=(0.5, 0.01),
        ncol=3,
        frameon=False,
        fontsize=12,
        handlelength=1.7,
        columnspacing=2.4,
        handletextpad=0.6,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor="white")
    fig.savefig(out_path.with_suffix(".png"), dpi=200, facecolor="white")
    print("wrote", out_path)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--runs",
        default="results/raw/11.15_locked_q8_v100",
        help="directory containing derived/all_runs.csv",
    )
    ap.add_argument("--out-dir", action="append", default=None,
                    help="output directory; repeatable")
    ap.add_argument("--only", choices=["A", "B"], default=None,
                    help="generate only one figure")
    args = ap.parse_args()

    df = pd.read_csv(Path(args.runs) / "derived" / "all_runs.csv")
    df = df[~df["response_text_empty"].astype(bool)]

    root = Path(__file__).resolve().parents[1]  # .../benchmark
    out_dirs = args.out_dir or [
        root.parents[2] / "token-and-bit-latex/latex手稿第三稿/latex手稿/中文/figures",
        root.parents[2] / "token-and-bit-latex/latex手稿第三稿/latex手稿/figures",
    ]

    for tag, experiment, basis, fname in FIGURES:
        if args.only and tag != args.only:
            continue
        table = aggregate(df, experiment, basis)
        for out in out_dirs:
            make_figure(table, Path(out) / fname)


if __name__ == "__main__":
    main()

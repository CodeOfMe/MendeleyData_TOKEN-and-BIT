#!/usr/bin/env python3
"""Audit Table 1 (tab:langs) measured bit/char from the 11.15 main batch.

Per language, over ALL valid runs of experiments A and B:
  * measured bit/char = sum(utf8_bits) / sum(char_count)   (paper column口径)
  * byte-width composition of response text (1B/2B/3B/4B share)
  * ASCII composition (spaces / digits / Latin letters / rest)
Cross-checks char & byte totals against derived/all_runs.csv.

Usage: python3 audit_table1_bitperchar.py
"""
import glob
import json
import os
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "results", "raw", "11.15_locked_q8_v100"))
CSV = os.path.join(ROOT, "derived", "all_runs.csv")
LANGS = ["eng_Latn", "spa_Latn", "deu_Latn", "fra_Latn", "rus_Cyrl", "kor_Hang", "zho_Hans", "jpn_Jpan"]


def one(fp):
    try:
        with open(fp, "r", encoding="utf-8") as f:
            t = json.load(f).get("response_text", "")
    except Exception:
        return None
    if not t:
        return None
    b = t.encode("utf-8")
    a = np.frombuffer(b, dtype=np.uint8)
    space = a == 0x20
    for c in (0x09, 0x0A, 0x0B, 0x0C, 0x0D):
        space |= a == c
    digit = (a >= 0x30) & (a <= 0x39)
    alpha = ((a >= 0x41) & (a <= 0x5A)) | ((a >= 0x61) & (a <= 0x7A))
    return (
        len(t),
        len(b),
        int((a < 0x80).sum()),          # 1-byte chars
        int(((a >= 0xC2) & (a <= 0xDF)).sum()),  # 2-byte chars
        int(((a >= 0xE0) & (a <= 0xEF)).sum()),  # 3-byte chars
        int(((a >= 0xF0) & (a <= 0xF4)).sum()),  # 4-byte chars
        int(space.sum()),
        int(digit.sum()),
        int(alpha.sum()),
    )


def main():
    df = pd.read_csv(CSV)
    v = df[df.response_text_empty == 0]
    print(f"{'lang':10} {'bit/char':>9} {'1B%':>6} {'2B%':>6} {'3B%':>6} {'4B%':>5}"
          f" {'ascii:sp%':>10} {'dig%':>5} {'lat%':>5} {'oth%':>5}  csv-check")
    with Pool(12) as p:
        for lang in LANGS:
            files = glob.glob(os.path.join(ROOT, "*", f"*__{lang}__*.json"))
            rows = [r for r in p.map(one, files, chunksize=200) if r is not None]
            chars = sum(r[0] for r in rows)
            bits = sum(r[1] for r in rows) * 8
            n1 = sum(r[2] for r in rows)
            n2 = sum(r[3] for r in rows)
            n3 = sum(r[4] for r in rows)
            n4 = sum(r[5] for r in rows)
            sp = sum(r[6] for r in rows)
            dg = sum(r[7] for r in rows)
            lt = sum(r[8] for r in rows)
            oth = n1 - sp - dg - lt
            c = v[v.language == lang]
            ok = "ok" if (chars == int(c.char_count.sum()) and bits // 8 == int(c.utf8_bytes.sum())) else "MISMATCH"
            tot = n1 + n2 + n3 + n4
            print(f"{lang:10} {bits/chars:9.4f} {n1/tot*100:6.2f} {n2/tot*100:6.2f} {n3/tot*100:6.2f} {n4/tot*100:5.2f}"
                  f" {sp/n1*100:10.2f} {dg/n1*100:5.2f} {lt/n1*100:5.2f} {oth/n1*100:5.2f}  {ok} (runs={len(rows)}, chars={chars})")


if __name__ == "__main__":
    main()

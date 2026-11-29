"""
build_dataset.py — Build a FLORES-200 derived aligned multilingual sample set.

The spec (§6) requires "semantically equivalent / content-equivalent multilingual
test samples". FLORES-200 is the canonical choice: each row in `devtest` is a
human-translated parallel sentence across 200+ languages.

Sources in priority order:

1. `yash9439/flores200` on HuggingFace — single Parquet per split (1012 devtest
   sentences, 204 languages). No auth needed. Recommended.
2. `facebookresearch/flores` GitHub release tarball — kept as a fallback for
   environments without network access to HuggingFace.

This script:

1. Downloads (or reuses) the devtest data.
2. Filters the language codes configured in `configs/config.yaml`.
3. Selects `num_samples` rows (deterministic — `seed=42`).
4. Writes `datasets/samples.jsonl` — one JSON object per line:

       {
         "sample_id": "s0001",
         "flores_line_no": 12,
         "texts": {"eng_Latn": "...", "zho_Hans": "...", ...}
       }

5. Writes `datasets/dataset_info.json` with provenance metadata.

Run:
    python3 -m datasets.build_dataset --config configs/config.yaml
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Dict, List

import yaml

try:
    import pandas as pd
except ImportError as e:
    print("[flores] pandas is required: pip install pandas pyarrow", file=sys.stderr)
    raise


# --------------------------------------------------------------------------- #
HF_PARQUET_URL = (
    "https://huggingface.co/datasets/yash9439/flores200/resolve/main/devtest.parquet"
)
GITHUB_RELEASE_URL = (
    "https://github.com/facebookresearch/flores/releases/download/v1.0-rc.3/"
    "flores200_dataset.tar.gz"
)


# --------------------------------------------------------------------------- #
def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_config(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 1024:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[flores] downloading {url} -> {dest}", file=sys.stderr)
    req = urllib.request.Request(url, headers={"User-Agent": "token-benchmark/0.1"})
    with urllib.request.urlopen(req, timeout=180) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 16)


# --------------------------------------------------------------------------- #
def load_dataframe(cache_dir: Path) -> "pd.DataFrame":
    """Return a DataFrame indexed by row, with one column per language code."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = cache_dir / "flores200_devtest.parquet"
    try:
        _download(HF_PARQUET_URL, parquet_path)
        return pd.read_parquet(parquet_path)
    except Exception as exc:
        print(f"[flores] HF parquet failed ({exc}); trying tarball fallback", file=sys.stderr)

    tar_path = cache_dir / "flores200_dataset.tar.gz"
    extract_dir = cache_dir / "extracted"
    _download(GITHUB_RELEASE_URL, tar_path)
    if not extract_dir.exists() or not any(extract_dir.glob("*.dev")):
        extract_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tar_path, "r:gz") as tar:
            tar.extractall(extract_dir)
    cols: Dict[str, List[str]] = {}
    for fp in sorted(extract_dir.glob("*.dev")):
        lang = fp.stem
        cols[lang] = [line.rstrip("\n") for line in fp.open(encoding="utf-8")
                      if line.strip()]
    return pd.DataFrame(cols)


# --------------------------------------------------------------------------- #
def build_samples(cfg: dict) -> dict:
    seed = cfg["dataset"].get("selection_seed", 42)
    rng = random.Random(seed)
    root = _project_root()
    cache = root / "datasets" / "_cache"

    df = load_dataframe(cache)
    lang_codes = [lang["code"] for lang in cfg["languages"]]
    missing = [c for c in lang_codes if c not in df.columns]
    if missing:
        raise RuntimeError(f"requested language codes not in dataset: {missing}")

    print(f"[flores] loaded {df.shape[0]} sentences, "
          f"{df.shape[1]} languages", file=sys.stderr)

    n = min(cfg["dataset"]["num_samples"], len(df))
    indices = list(range(len(df)))
    rng.shuffle(indices)
    indices = indices[:n]

    samples: List[dict] = []
    for i, idx in enumerate(indices):
        samples.append({
            "sample_id": f"s{i:04d}",
            "flores_line_no": int(idx),
            "texts": {code: str(df[code].iloc[idx]) for code in lang_codes},
        })

    out_path = root / "datasets" / "samples.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for s in samples:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")

    digest = hashlib.sha256(out_path.read_bytes()).hexdigest()

    info = {
        "dataset": "FLORES-200 (devtest split)",
        "source": "https://huggingface.co/datasets/yash9439/flores200",
        "original_release": "https://github.com/facebookresearch/flores",
        "license": "CC-BY-SA-4.0",
        "num_languages_loaded": len(lang_codes),
        "languages": lang_codes,
        "sentences_per_language": len(df),
        "samples_written": len(samples),
        "selection_seed": seed,
        "file": str(out_path.relative_to(root)),
        "sha256": digest,
    }
    info_path = root / "datasets" / "dataset_info.json"
    info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2))
    print(f"[flores] wrote {len(samples)} samples to {out_path}", file=sys.stderr)
    return info


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/config.yaml", type=Path)
    args = parser.parse_args()
    cfg = load_config(args.config)
    info = build_samples(cfg)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

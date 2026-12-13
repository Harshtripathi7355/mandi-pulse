"""Evaluate entity resolution against hand-labelled pairs.

Two steps:

1. ``python -m entity_resolution.evaluate sample --n 200``
   writes ``labelled_pairs.csv`` with candidate pairs (same state + district) for a human to
   fill the ``label`` column with Y (same mandi) / N (different). The sample is stratified
   over score bands so it covers easy merges, the review band and near-misses.

2. ``python -m entity_resolution.evaluate score``
   compares predictions with the labels at the current thresholds and prints precision,
   recall, F1 plus a threshold sweep (also written to ``output/er_evaluation.json``).

Prediction for a pair = 1 if score >= auto threshold (what the pipeline merges without a human).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from itertools import combinations
from pathlib import Path

from entity_resolution.match_markets import (
    AUTO_THRESHOLD,
    ER_DIR,
    OUTPUT_DIR,
    RawMarket,
    read_raw_markets,
    score,
)

LABELS_FILE = ER_DIR / "labelled_pairs.csv"
BANDS = [(95, 101), (85, 95), (75, 85), (60, 75), (0, 60)]


def candidate_pairs(markets: list[RawMarket]) -> list[tuple[RawMarket, RawMarket, float]]:
    by_block: dict[tuple, list[RawMarket]] = {}
    for m in markets:
        by_block.setdefault(m.block, []).append(m)
    out = []
    for members in by_block.values():
        for a, b in combinations(sorted(members, key=lambda m: m.key), 2):
            out.append((a, b, score(a.market, b.market)))
    return out


def sample_pairs(
    pairs: list[tuple[RawMarket, RawMarket, float]], n: int, seed: int = 7
) -> list[tuple[RawMarket, RawMarket, float]]:
    rng = random.Random(seed)
    per_band = max(1, n // len(BANDS))
    chosen = []
    for lo, hi in BANDS:
        band = [p for p in pairs if lo <= p[2] < hi]
        rng.shuffle(band)
        chosen.extend(band[:per_band])
    leftovers = [p for p in pairs if p not in chosen]
    rng.shuffle(leftovers)
    chosen.extend(leftovers[: max(0, n - len(chosen))])
    return sorted(chosen, key=lambda p: -p[2])


def metrics(rows: list[dict], threshold: float) -> dict:
    tp = fp = fn = tn = 0
    for r in rows:
        truth = r["label"].strip().upper() == "Y"
        pred = float(r["score"]) >= threshold
        tp += truth and pred
        fp += (not truth) and pred
        fn += truth and not pred
        tn += (not truth) and not pred
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    return {
        "threshold": threshold,
        "n": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def read_labels(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("label", "").strip().upper() in {"Y", "N"}]
    for r in rows:  # rescore so the evaluation always reflects the current scorer
        r["score"] = score(r["market_a"], r["market_b"])
    return rows


def cmd_sample(args) -> int:
    pairs = sample_pairs(candidate_pairs(read_raw_markets(args.db)), args.n)
    if args.out.exists() and not args.force:
        print(f"{args.out} exists (use --force to overwrite your labels)")
        return 1
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["state", "district", "market_a", "market_b", "score", "label"])
        for a, b, s in pairs:
            w.writerow([a.state, a.district, a.market, b.market, s, ""])
    print(f"wrote {len(pairs)} pairs to {args.out}; fill 'label' with Y/N")
    return 0


def cmd_score(args) -> int:
    rows = read_labels(args.labels)
    if not rows:
        print("no labelled rows (label column must be Y or N)")
        return 1
    result = {
        "at_auto_threshold": metrics(rows, args.auto),
        "sweep": [metrics(rows, t) for t in range(60, 101, 5)],
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "er_evaluation.json").write_text(json.dumps(result, indent=2))
    m = result["at_auto_threshold"]

    def fmt(x):
        return "n/a" if x is None else f"{x:.3f}"

    print(
        f"pairs={m['n']} threshold={args.auto} precision={fmt(m['precision'])} "
        f"recall={fmt(m['recall'])} f1={fmt(m['f1'])}"
    )
    for s in result["sweep"]:
        print(
            f"  t={s['threshold']:>3}: P={fmt(s['precision'])} R={fmt(s['recall'])} "
            f"F1={fmt(s['f1'])}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    from ingestion.config import get_settings

    parser = argparse.ArgumentParser(description="Entity-resolution evaluation")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sample")
    p.add_argument("--db", type=Path, default=get_settings().duckdb_path)
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--out", type=Path, default=LABELS_FILE)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_sample)
    s = sub.add_parser("score")
    s.add_argument("--labels", type=Path, default=LABELS_FILE)
    s.add_argument("--auto", type=float, default=AUTO_THRESHOLD)
    s.set_defaults(func=cmd_score)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

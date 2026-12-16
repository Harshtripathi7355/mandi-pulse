"""Resolve raw mandi names to canonical markets.

Pipeline
--------
1. **Blocking** – only names within the same (state, district) are fuzzy-compared; this keeps
   the comparison count to sum(n_d^2) over districts instead of n^2 over India.
2. **Scoring** – on normalised names (normalize.py): exact normalised match = 100, else
   ``0.6 * token_sort_ratio + 0.4 * partial_ratio`` (rapidfuzz).
3. **Decisions** – score >= ``auto`` merges; ``review`` <= score < ``auto`` goes to the review
   queue; lower stays separate. Human decisions in ``review_decisions.csv`` (Y/N) override.
4. **Renamed districts** – an exact-match pass across districts of one state links the same
   market under a renamed or carved-out district (``district_merges``).
5. **Clustering** – union-find over merge edges.
6. **Stable ids** – a cluster keeps the canonical id its members had in the previous run, so ids
   do not churn when a new spelling becomes the most frequent one.

Usage::

    python -m entity_resolution.match_markets            # reads raw names from DuckDB
"""

from __future__ import annotations

import argparse
import collections
import csv
import logging
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from rapidfuzz import fuzz

from entity_resolution.normalize import (
    display_name,
    has_boilerplate,
    market_id,
    market_qualifiers,
    normalize_market_name,
    numeral_tokens,
)

log = logging.getLogger("match_markets")

ER_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ER_DIR / "output"
DECISIONS_FILE = ER_DIR / "review_decisions.csv"
# Shared with dbt (stg_agmarknet__prices): "Keralam" and "Kerala" are the same state.
STATE_NAMES_FILE = ER_DIR.parent / "dbt" / "mandi" / "seeds" / "state_names.csv"

AUTO_THRESHOLD = 92.0
REVIEW_THRESHOLD = 75.0


@dataclass(frozen=True)
class RawMarket:
    state: str
    district: str
    market: str
    n_rows: int = 1

    @property
    def block(self) -> tuple[str, str]:
        return (self.state.strip().upper(), self.district.strip().upper())

    @property
    def key(self) -> tuple[str, str, str]:
        return (*self.block, " ".join(self.market.split()).upper())


@dataclass
class Alias:
    state: str
    district: str
    market: str
    canonical_market_id: str
    canonical_market_name: str
    method: str
    score: float


@dataclass(frozen=True)
class Pair:
    state: str
    district: str
    market_a: str
    market_b: str
    score: float
    # why the pair was not merged automatically: "spelling" (fuzzy score in the review band),
    # "yard_type" or "numbering" (capped at QUALIFIER_CAP: usually two different yards)
    reason: str = "spelling"
    rows_a: int = 0
    rows_b: int = 0


# Upper bound for pairs whose yard-type qualifiers or numbering differ on one side only: they
# can reach the review queue but are never merged without a human decision.
QUALIFIER_CAP = 90.0


def score(a: str, b: str) -> float:
    na, nb = normalize_market_name(a), normalize_market_name(b)
    if not na or not nb:
        return 0.0
    num_a, num_b = numeral_tokens(a), numeral_tokens(b)
    if num_a and num_b and num_a != num_b:
        return 0.0  # "Mannargudi I" vs "Mannargudi II": different markets
    if na == nb:
        s = 100.0
    else:
        s = round(0.6 * fuzz.token_sort_ratio(na, nb) + 0.4 * fuzz.partial_ratio(na, nb), 2)
    if num_a != num_b or market_qualifiers(a) != market_qualifiers(b):
        s = min(s, QUALIFIER_CAP)
    return s


def review_reason(a: str, b: str) -> str:
    """Why a review-band pair was not merged: numbering, yard type, or only spelling."""
    if numeral_tokens(a) != numeral_tokens(b):
        return "numbering"
    if market_qualifiers(a) != market_qualifiers(b):
        return "yard_type"
    return "spelling"


class _UnionFind:
    def __init__(self, items: Iterable) -> None:
        self.parent = {i: i for i in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _decision_key(state: str, district: str, a: str, b: str) -> tuple:
    x, y = sorted([" ".join(a.split()).upper(), " ".join(b.split()).upper()])
    return (state.strip().upper(), district.strip().upper(), x, y)


def load_decisions(path: Path = DECISIONS_FILE) -> dict[tuple, bool]:
    if not path.exists():
        return {}
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            decision = (row.get("decision") or "").strip().upper()
            if decision in {"Y", "N"}:
                out[
                    _decision_key(row["state"], row["district"], row["market_a"], row["market_b"])
                ] = decision == "Y"
    return out


def load_previous(path: Path) -> dict[tuple[str, str, str], str]:
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {
            RawMarket(r["state"], r["district"], r["market"]).key: r["canonical_market_id"]
            for r in csv.DictReader(fh)
        }


# Two districts of one state are treated as the same area (a rename, or a district carved out
# of another) when at least this many market names match exactly after normalisation.
MIN_SHARED_DISTRICT_NAMES = 2


def _signature(m: RawMarket) -> tuple | None:
    """Exact-match key for the cross-district pass: normalised name, yard type and numbering."""
    name = normalize_market_name(m.market)
    if not name:
        return None
    return (m.block[0], name, market_qualifiers(m.market), numeral_tokens(m.market))


def district_merges(
    markets: list[RawMarket],
    decisions: dict[tuple, bool] | None = None,
    min_shared: int = MIN_SHARED_DISTRICT_NAMES,
) -> list[tuple[RawMarket, RawMarket]]:
    """Pairs of the same market recorded under two districts of the same state.

    Blocking on district splits a market's history when its district is renamed ("Belgaum" ->
    "Belagavi") or carved out ("Raigarh" -> "Sarangarh Bilaigarh"). Two districts are linked
    only if they share at least ``min_shared`` exactly matching market names, so one common
    town name in two unrelated districts is never enough. Within linked districts, only exact
    matches (same normalised name, yard type and numbering) are merged. A human "N" decision
    with ``district`` written as ``"<district a>|<district b>"`` vetoes a pair.
    """
    decisions = decisions or {}
    by_sig: dict[tuple, dict[str, list[RawMarket]]] = collections.defaultdict(
        lambda: collections.defaultdict(list)
    )
    for m in markets:
        sig = _signature(m)
        if sig is not None:
            by_sig[sig][m.block[1]].append(m)

    shared: collections.Counter = collections.Counter()
    for districts in by_sig.values():
        for d1, d2 in combinations(sorted(districts), 2):
            shared[(d1, d2)] += 1

    pairs: list[tuple[RawMarket, RawMarket]] = []
    for districts in by_sig.values():
        for d1, d2 in combinations(sorted(districts), 2):
            if shared[(d1, d2)] < min_shared:
                continue
            for a in districts[d1]:
                for b in districts[d2]:
                    vetoed = any(
                        decisions.get(_decision_key(a.state, pair, a.market, b.market)) is False
                        for pair in (f"{d1}|{d2}", f"{d2}|{d1}")
                    )
                    if not vetoed:
                        pairs.append((a, b))
    return pairs


def resolve(
    markets: list[RawMarket],
    *,
    decisions: dict[tuple, bool] | None = None,
    previous: dict[tuple[str, str, str], str] | None = None,
    auto: float = AUTO_THRESHOLD,
    review: float = REVIEW_THRESHOLD,
) -> tuple[list[Alias], list[Pair]]:
    decisions = decisions or {}
    previous = previous or {}

    # merge exact duplicates (same key) by summing rows; sorted so that the spelling kept for
    # names differing only in case ("JASDAN APMC" / "Jasdan APMC") does not depend on input order
    merged: dict[tuple, RawMarket] = {}
    for m in sorted(markets, key=lambda m: (m.key, m.market, m.state, m.district)):
        if m.key in merged:
            old = merged[m.key]
            merged[m.key] = RawMarket(old.state, old.district, old.market, old.n_rows + m.n_rows)
        else:
            merged[m.key] = m

    blocks: dict[tuple, list[RawMarket]] = collections.defaultdict(list)
    for m in merged.values():
        blocks[m.block].append(m)

    uf = _UnionFind(merged)
    best_score: dict[tuple, float] = collections.defaultdict(float)
    candidates: list[tuple[RawMarket, RawMarket, float]] = []
    for members in blocks.values():
        members.sort(key=lambda m: m.key)
        for a, b in combinations(members, 2):
            s = score(a.market, b.market)
            decided = decisions.get(_decision_key(a.state, a.district, a.market, b.market))
            if decided is True or (decided is None and s >= auto):
                uf.union(a.key, b.key)
                best_score[a.key] = max(best_score[a.key], s)
                best_score[b.key] = max(best_score[b.key], s)
            elif decided is None and s >= review:
                candidates.append((a, b, s))

    # Second pass: the same market under a renamed or newly carved-out district
    # ("Belgaum" -> "Belagavi", "Raigarh" -> "Sarangarh Bilaigarh").
    for a, b in district_merges(list(merged.values()), decisions):
        if uf.find(a.key) != uf.find(b.key):
            uf.union(a.key, b.key)
            for m in (a, b):
                best_score[m.key] = max(best_score[m.key], 100.0)

    # only ask a human about pairs that did not end up merged transitively
    review_pairs = [
        Pair(
            a.state,
            a.district,
            a.market,
            b.market,
            sc,
            review_reason(a.market, b.market),
            a.n_rows,
            b.n_rows,
        )
        for a, b, sc in candidates
        if uf.find(a.key) != uf.find(b.key)
    ]

    clusters: dict[tuple, list[RawMarket]] = collections.defaultdict(list)
    for key in sorted(merged):
        clusters[uf.find(key)].append(merged[key])

    aliases: list[Alias] = []
    used_ids: set[str] = set()
    for cluster in sorted(clusters.values(), key=lambda c: min(m.key for m in c)):
        # canonical display name: prefer a spelling without boilerplate (APMC, F&V ...),
        # then the most rows, then the shortest, then alphabetical
        rep = sorted(
            cluster,
            key=lambda m: (has_boilerplate(m.market), -m.n_rows, len(m.market), m.market),
        )[0]
        canon_name = display_name(" ".join(rep.market.split()))
        prev_ids = collections.Counter(previous[m.key] for m in cluster if m.key in previous)
        canon_id = next(
            (pid for pid, _ in prev_ids.most_common() if pid not in used_ids),
            market_id(rep.state, rep.district, canon_name),
        )
        if canon_id in used_ids:  # e.g. a previous cluster was split by a "N" decision
            canon_id = market_id(rep.state, rep.district, rep.market)
        used_ids.add(canon_id)
        for m in cluster:
            if len(cluster) == 1:
                method = "singleton"
            elif m is rep:
                method = "representative"
            elif m.block != rep.block:  # linked through a renamed or split district
                method = "district_merge"
            else:
                method = "fuzzy_merge"
            aliases.append(
                Alias(
                    state=m.state,
                    district=m.district,
                    market=m.market,
                    canonical_market_id=canon_id,
                    canonical_market_name=canon_name,
                    method=method,
                    score=best_score.get(m.key, 100.0),
                )
            )
    aliases.sort(key=lambda a: (a.state, a.district, a.market))
    # spelling variants first: they are the pairs most likely to be the same market
    review_pairs.sort(key=lambda p: (p.reason != "spelling", -p.score, p.state, p.district))
    return aliases, review_pairs


def load_state_names(path: Path = STATE_NAMES_FILE) -> dict[str, str]:
    """Upper-cased raw state name -> standard state name (same mapping as dbt staging)."""
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {
            " ".join(r["state_key"].split()).upper(): r["state_name"] for r in csv.DictReader(fh)
        }


def standard_state(state: str, names: dict[str, str]) -> str:
    return names.get(" ".join(state.split()).upper(), state)


def read_raw_markets(db_path: Path, state_names: dict[str, str] | None = None) -> list[RawMarket]:
    import duckdb

    names = load_state_names() if state_names is None else state_names

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        rows = con.execute(
            """
            select
                trim(regexp_replace(state, '\\s+', ' ', 'g')),
                trim(regexp_replace(district, '\\s+', ' ', 'g')),
                trim(regexp_replace(market, '\\s+', ' ', 'g')),
                count(*)
            from raw.agmarknet_prices
            where market is not null and state is not null and district is not null
            group by all
            """
        ).fetchall()
    finally:
        con.close()
    return [RawMarket(standard_state(s, names), d, m, n) for s, d, m, n in rows]


def write_outputs(aliases: list[Alias], pairs: list[Pair], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "market_aliases.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "state",
                "district",
                "market",
                "canonical_market_id",
                "canonical_market_name",
                "method",
                "score",
            ]
        )
        for a in aliases:
            w.writerow(
                [
                    a.state,
                    a.district,
                    a.market,
                    a.canonical_market_id,
                    a.canonical_market_name,
                    a.method,
                    a.score,
                ]
            )
    with open(out_dir / "review_queue.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "state",
                "district",
                "market_a",
                "market_b",
                "score",
                "reason",
                "rows_a",
                "rows_b",
                "decision",
            ]
        )
        for p in pairs:
            w.writerow(
                [
                    p.state,
                    p.district,
                    p.market_a,
                    p.market_b,
                    p.score,
                    p.reason,
                    p.rows_a,
                    p.rows_b,
                    "",
                ]
            )


def main(argv: list[str] | None = None) -> int:
    from ingestion.config import get_settings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Resolve raw mandi names")
    parser.add_argument("--db", type=Path, default=get_settings().duckdb_path)
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--decisions", type=Path, default=DECISIONS_FILE)
    parser.add_argument("--auto", type=float, default=AUTO_THRESHOLD)
    parser.add_argument("--review", type=float, default=REVIEW_THRESHOLD)
    args = parser.parse_args(argv)

    markets = read_raw_markets(args.db)
    previous = load_previous(args.out_dir / "market_aliases.csv")
    aliases, pairs = resolve(
        markets,
        decisions=load_decisions(args.decisions),
        previous=previous,
        auto=args.auto,
        review=args.review,
    )
    write_outputs(aliases, pairs, args.out_dir)
    n_raw = len({a.canonical_market_id for a in aliases}), len(aliases)
    print(
        f"raw_names={n_raw[1]} canonical_markets={n_raw[0]} "
        f"reduction_pct={100 * (1 - n_raw[0] / n_raw[1]) if n_raw[1] else 0:.1f} "
        f"review_queue={len(pairs)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

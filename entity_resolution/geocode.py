"""Geocode canonical markets with OpenStreetMap Nominatim.

Policy compliance (https://operations.osmfoundation.org/policies/nominatim/):
  * at most 1 request per second, single thread
  * identifying User-Agent
  * every response is cached (``output/geocode_cache.csv``) and never re-requested

Strategy per market:
  1. ``"<market>, <district>, <state>, India"`` -> accept only if the result's state matches
  2. else ``"<district>, <state>, India"`` -> district centroid (confidence ``district_centroid``)
  3. else ``not_found`` (no coordinates; excluded from distance-based marts)

Usage::

    python -m entity_resolution.geocode [--limit 50]
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from rapidfuzz import fuzz

from entity_resolution.match_markets import OUTPUT_DIR
from entity_resolution.normalize import normalize_market_name

log = logging.getLogger("geocode")

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "mandi-pulse/0.1 (+https://github.com/Harshtripathi7355/mandi-pulse)"
CACHE_FIELDS = ["query", "found", "lat", "lon", "state", "display_name"]

Fetcher = Callable[[str], list[dict[str, Any]]]


def nominatim_fetcher(min_interval: float = 1.1) -> Fetcher:
    client = httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT})
    last = [0.0]

    def fetch(query: str) -> list[dict[str, Any]]:
        wait = min_interval - (time.monotonic() - last[0])
        if wait > 0:
            time.sleep(wait)
        last[0] = time.monotonic()
        resp = client.get(
            NOMINATIM_URL,
            params={
                "q": query,
                "format": "jsonv2",
                "countrycodes": "in",
                "addressdetails": 1,
                "limit": 3,
            },
        )
        resp.raise_for_status()
        return resp.json()

    return fetch


class GeocodeCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows: dict[str, dict[str, str]] = {}
        if path.exists():
            with open(path, newline="", encoding="utf-8") as fh:
                self.rows = {r["query"]: r for r in csv.DictReader(fh)}

    def get(self, query: str) -> dict[str, str] | None:
        return self.rows.get(query)

    def put(self, query: str, hit: dict[str, Any] | None) -> dict[str, str]:
        row = {
            "query": query,
            "found": "1" if hit else "0",
            "lat": str(hit["lat"]) if hit else "",
            "lon": str(hit["lon"]) if hit else "",
            "state": (hit or {}).get("address", {}).get("state", ""),
            "display_name": (hit or {}).get("display_name", ""),
        }
        self.rows[query] = row
        return row

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=CACHE_FIELDS)
            w.writeheader()
            for q in sorted(self.rows):
                w.writerow(self.rows[q])


# Agmarknet state spellings that differ from OpenStreetMap's.
STATE_ALIASES = {
    "nct of delhi": "Delhi",
    "keralam": "Kerala",
    "chattisgarh": "Chhattisgarh",
    "pondicherry": "Puducherry",
    "orissa": "Odisha",
    "uttaranchal": "Uttarakhand",
}
_BRACKETED = re.compile(r"\(.*?\)")


def canonical_state(state: str) -> str:
    return STATE_ALIASES.get(" ".join(state.lower().split()), state)


def place_name(name: str) -> str:
    """Searchable place name: bracketed parts and yard boilerplate removed.

    "Sendhwa(F&V) APMC" -> "Sendhwa", "Athur(Uzhavar Sandhai )" -> "Athur",
    "Kozhikode(Calicut)" -> "Kozhikode". Falls back to the raw name if nothing is left.
    """
    core = normalize_market_name(_BRACKETED.sub(" ", name)) or normalize_market_name(name)
    return " ".join(w.capitalize() for w in core.split()) or name.strip()


def _state_matches(hit: dict[str, Any], state: str) -> bool:
    got = (hit.get("address") or {}).get("state", "")
    want = canonical_state(state)
    return bool(got) and fuzz.token_sort_ratio(got.lower(), want.lower()) >= 80


def lookup(query: str, state: str, cache: GeocodeCache, fetch: Fetcher) -> dict[str, str]:
    cached = cache.get(query)
    if cached is not None:
        return cached
    try:
        results = fetch(query)
    except httpx.HTTPError as exc:
        log.warning("geocode failed for %r: %s (not cached)", query, exc)
        return {"query": query, "found": "0", "lat": "", "lon": ""}
    hit = next((r for r in results if _state_matches(r, state)), None)
    return cache.put(query, hit)


def geocode_markets(
    markets: list[dict[str, str]], cache: GeocodeCache, fetch: Fetcher, limit: int | None = None
) -> list[dict[str, Any]]:
    out = []
    new_requests = 0
    for m in markets:
        state = canonical_state(m["state"])
        district = place_name(m["district"])
        q_market = f"{place_name(m['canonical_market_name'])}, {district}, {state}, India"
        q_district = f"{district}, {state}, India"
        budget_left = limit is None or new_requests < limit
        if not budget_left and cache.get(q_market) is None:
            # out of request budget this run: keep the market listed, geocode next run
            out.append(
                {
                    "canonical_market_id": m["canonical_market_id"],
                    "lat": None,
                    "lon": None,
                    "geocode_confidence": "pending",
                    "geocode_query": q_market,
                }
            )
            continue
        new_requests += cache.get(q_market) is None
        row = lookup(q_market, m["state"], cache, fetch)
        confidence, query = "market", q_market
        if row.get("found") != "1":
            new_requests += cache.get(q_district) is None
            row = lookup(q_district, m["state"], cache, fetch)
            confidence, query = "district_centroid", q_district
        if row.get("found") != "1":
            confidence = "not_found"
        out.append(
            {
                "canonical_market_id": m["canonical_market_id"],
                "lat": float(row["lat"]) if row.get("found") == "1" else None,
                "lon": float(row["lon"]) if row.get("found") == "1" else None,
                "geocode_confidence": confidence,
                "geocode_query": query,
            }
        )
    return out


def canonical_markets(aliases_csv: Path) -> list[dict[str, str]]:
    seen: dict[str, dict[str, str]] = {}
    with open(aliases_csv, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            seen.setdefault(r["canonical_market_id"], r)
    return [seen[k] for k in sorted(seen)]


def write_geocodes(rows: list[dict[str, Any]], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["canonical_market_id", "lat", "lon", "geocode_confidence", "geocode_query"],
        )
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Geocode canonical markets (Nominatim)")
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--limit", type=int, default=None, help="max new markets this run")
    args = parser.parse_args(argv)

    cache = GeocodeCache(args.out_dir / "geocode_cache.csv")
    markets = canonical_markets(args.out_dir / "market_aliases.csv")
    try:
        rows = geocode_markets(markets, cache, nominatim_fetcher(), limit=args.limit)
    finally:
        cache.save()
    write_geocodes(rows, args.out_dir / "market_geocodes.csv")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["geocode_confidence"]] = counts.get(r["geocode_confidence"], 0) + 1
    print(json.dumps({"markets": len(markets), "geocoded_this_run": len(rows), **counts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

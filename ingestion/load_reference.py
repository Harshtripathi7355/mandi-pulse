"""Load entity-resolution outputs (CSV files) into DuckDB raw tables.

``raw.market_aliases`` and ``raw.market_geocodes`` are fully replaced on every load.

Usage::

    python -m ingestion.load_reference                          # entity_resolution/output/*
    python -m ingestion.load_reference --geocodes tests/fixtures/market_geocodes.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from entity_resolution.match_markets import OUTPUT_DIR
from entity_resolution.normalize import market_id
from ingestion.config import get_settings
from ingestion.load_raw import connect


def _read(path: Path) -> list[dict[str, str]]:
    if not path or not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _insert_many(con, sql: str, rows: list) -> None:
    if rows:  # duckdb's executemany rejects an empty parameter list
        con.executemany(sql, rows)


def _key(r: dict[str, str]) -> tuple[str, str, str]:
    return (
        r["state"].strip().upper(),
        r["district"].strip().upper(),
        " ".join(r["market"].split()).upper(),
    )


def _num(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def load_reference(db_path: Path, aliases_csv: Path | None, geocodes_csv: Path | None) -> dict:
    aliases = _read(aliases_csv) if aliases_csv else []
    geocodes = _read(geocodes_csv) if geocodes_csv else []
    con = connect(db_path)
    try:
        con.execute("BEGIN")
        if aliases_csv is not None:
            con.execute("DELETE FROM raw.market_aliases")
            _insert_many(
                con,
                "INSERT INTO raw.market_aliases VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    [
                        r["state"],
                        r["district"],
                        r["market"],
                        r["canonical_market_id"],
                        r["canonical_market_name"],
                        r.get("method"),
                        _num(r.get("score")),
                    ]
                    for r in aliases
                ],
            )
        if geocodes_csv is not None:
            con.execute("DELETE FROM raw.market_geocodes")
            # files keyed by (state, district, market) (e.g. test fixtures) are mapped to the
            # canonical id through the aliases, falling back to the raw-name id
            alias_lookup = {_key(r): r["canonical_market_id"] for r in aliases}
            rows, seen = [], set()
            for r in geocodes:
                mid = r.get("canonical_market_id") or alias_lookup.get(
                    _key(r), market_id(r["state"], r["district"], r["market"])
                )
                if mid in seen:
                    continue
                seen.add(mid)
                rows.append(
                    [
                        mid,
                        _num(r.get("lat")),
                        _num(r.get("lon")),
                        r.get("geocode_confidence"),
                        r.get("geocode_query"),
                    ]
                )
            _insert_many(con, "INSERT INTO raw.market_geocodes VALUES (?, ?, ?, ?, ?)", rows)
        con.execute("COMMIT")
    finally:
        con.close()
    return {"aliases": len(aliases), "geocodes": len(geocodes)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=get_settings().duckdb_path)
    parser.add_argument("--aliases", type=Path, default=OUTPUT_DIR / "market_aliases.csv")
    parser.add_argument("--geocodes", type=Path, default=OUTPUT_DIR / "market_geocodes.csv")
    args = parser.parse_args(argv)
    print(load_reference(args.db, args.aliases, args.geocodes))
    return 0


if __name__ == "__main__":
    sys.exit(main())

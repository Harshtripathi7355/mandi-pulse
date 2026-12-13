"""Load raw-zone partitions into DuckDB (``raw.agmarknet_prices``).

Every API field is kept as text, exactly as received (typing happens in dbt staging), plus
lineage columns ``_ingest_date``, ``_source``, ``_source_file``, ``_loaded_at``, ``_record_hash``.

Idempotent: loading a partition first deletes every row of that (source, ingest_date),
so reloading the same date never duplicates rows.

Usage::

    python -m ingestion.load_raw                      # every partition found in the raw zone
    python -m ingestion.load_raw --date 2026-12-20    # one ingest date
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb

from ingestion.config import get_settings
from ingestion.raw_zone import list_partitions, read_manifest, read_part_file

log = logging.getLogger("load_raw")

# Canonical raw columns. Incoming keys are matched case-insensitively (some resources use
# "Arrival_Date", others "arrival_date"); unknown keys are kept in ``_extra`` as JSON.
RAW_COLUMNS = [
    "state",
    "district",
    "market",
    "commodity",
    "variety",
    "grade",
    "arrival_date",
    "min_price",
    "max_price",
    "modal_price",
    "commodity_code",
]

DDL = f"""
CREATE SCHEMA IF NOT EXISTS raw;
CREATE TABLE IF NOT EXISTS raw.agmarknet_prices (
    {", ".join(f"{c} VARCHAR" for c in RAW_COLUMNS)},
    _extra        VARCHAR,
    _record_hash  VARCHAR,
    _ingest_date  DATE,
    _source       VARCHAR,
    _source_file  VARCHAR,
    _loaded_at    TIMESTAMP
);
CREATE TABLE IF NOT EXISTS raw.ingest_manifests (
    _source        VARCHAR,
    _ingest_date   DATE,
    status         VARCHAR,
    rows           INTEGER,
    pages          INTEGER,
    total_reported INTEGER,
    checksum_sha256 VARCHAR,
    started_at     TIMESTAMP,
    finished_at    TIMESTAMP,
    manifest_json  VARCHAR,
    _loaded_at     TIMESTAMP
);
-- Entity-resolution output: every raw (state, district, market) -> canonical market.
CREATE TABLE IF NOT EXISTS raw.market_aliases (
    state                 VARCHAR,
    district              VARCHAR,
    market                VARCHAR,
    canonical_market_id   VARCHAR,
    canonical_market_name VARCHAR,
    method                VARCHAR,
    score                 DOUBLE
);
-- Geocoding cache output, keyed by canonical market.
CREATE TABLE IF NOT EXISTS raw.market_geocodes (
    canonical_market_id VARCHAR,
    lat                 DOUBLE,
    lon                 DOUBLE,
    geocode_confidence  VARCHAR,
    geocode_query       VARCHAR
);
-- dbt test outcomes, appended after every `dbt build` (scripts/record_dbt_results.py).
CREATE TABLE IF NOT EXISTS raw.dbt_test_results (
    run_id        VARCHAR,
    run_started_at TIMESTAMP,
    run_date      DATE,
    unique_id     VARCHAR,
    test_name     VARCHAR,
    status        VARCHAR,
    failures      INTEGER,
    severity      VARCHAR
);
"""


def _norm_key(key: str) -> str:
    return key.strip().lower().replace(" ", "_")


def normalise_record(rec: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {c: None for c in RAW_COLUMNS}
    extra: dict[str, Any] = {}
    for key, value in rec.items():
        k = _norm_key(key)
        if k in out:
            out[k] = None if value is None else str(value)
        else:
            extra[key] = value
    out["_extra"] = json.dumps(extra, ensure_ascii=False, sort_keys=True) if extra else None
    out["_record_hash"] = hashlib.md5(
        json.dumps(rec, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return out


def connect(db_path: Path) -> duckdb.DuckDBPyConnection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute(DDL)
    return con


def load_partition(con: duckdb.DuckDBPyConnection, part: Path) -> int:
    import pandas as pd

    manifest = read_manifest(part)
    source = manifest.get("source", part.parent.name)
    ingest_date = date.fromisoformat(manifest["ingest_date"])
    loaded_at = datetime.now(UTC).replace(tzinfo=None)

    rows: list[dict[str, Any]] = []
    for part_name in manifest["parts"]:
        rel = f"{source}/{part.name}/{part_name}"
        for rec in read_part_file(part / part_name):
            row = normalise_record(rec)
            row["_source_file"] = rel
            rows.append(row)

    df = pd.DataFrame(rows, columns=[*RAW_COLUMNS, "_extra", "_record_hash", "_source_file"])
    df["_ingest_date"] = ingest_date
    df["_source"] = source
    df["_loaded_at"] = loaded_at

    con.execute("BEGIN")
    try:
        con.execute(
            "DELETE FROM raw.agmarknet_prices WHERE _source = ? AND _ingest_date = ?",
            [source, ingest_date],
        )
        con.execute(
            "DELETE FROM raw.ingest_manifests WHERE _source = ? AND _ingest_date = ?",
            [source, ingest_date],
        )
        if len(df):
            con.register("incoming", df)
            con.execute("INSERT INTO raw.agmarknet_prices BY NAME SELECT * FROM incoming")
            con.unregister("incoming")
        con.execute(
            """INSERT INTO raw.ingest_manifests VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                source,
                ingest_date,
                manifest.get("status"),
                manifest.get("rows"),
                manifest.get("pages"),
                manifest.get("total_reported"),
                manifest.get("checksum_sha256"),
                _ts(manifest.get("started_at")),
                _ts(manifest.get("finished_at")),
                json.dumps(manifest, sort_keys=True),
                loaded_at,
            ],
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    log.info("loaded %s rows from %s", len(df), part)
    return len(df)


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value).astimezone(UTC).replace(tzinfo=None)


def load_all(
    db_path: Path,
    raw_dir: Path,
    *,
    sources: list[str] | None = None,
    only_date: date | None = None,
) -> int:
    if not sources:
        sources = (
            sorted(p.name for p in raw_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
            if raw_dir.exists()
            else []
        )
    total = 0
    con = connect(db_path)
    try:
        for source in sources:
            for part in list_partitions(raw_dir, source):
                if only_date and part.name != f"ingest_date={only_date.isoformat()}":
                    continue
                total += load_partition(con, part)
    finally:
        con.close()
    return total


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Load raw partitions into DuckDB")
    parser.add_argument("--date", type=date.fromisoformat, default=None)
    parser.add_argument("--raw-dir", type=Path, default=settings.raw_dir)
    parser.add_argument("--db", type=Path, default=settings.duckdb_path)
    parser.add_argument("--source", action="append", default=None)
    args = parser.parse_args(argv)
    n = load_all(args.db, args.raw_dir, sources=args.source, only_date=args.date)
    print(f"loaded_rows={n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

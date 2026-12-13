"""Append the test outcomes of a dbt invocation (target/run_results.json) to
``raw.dbt_test_results`` so the Data Health view can chart them over time."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from ingestion.config import REPO_ROOT, get_settings
from ingestion.load_raw import connect

RUN_RESULTS = REPO_ROOT / "dbt" / "mandi" / "target" / "run_results.json"


def record(run_results: Path, db_path: Path, run_date: date | None = None) -> dict:
    data = json.loads(run_results.read_text())
    meta = data["metadata"]
    started = datetime.fromisoformat(meta["generated_at"].replace("Z", "+00:00")).replace(
        tzinfo=None
    )
    run_date = run_date or started.date()
    rows = [
        [
            meta["invocation_id"],
            started,
            run_date,
            r["unique_id"],
            r["unique_id"].split(".")[2],
            r["status"],
            r.get("failures"),
            "warn" if r["status"] == "warn" else "error",
        ]
        for r in data["results"]
        if r["unique_id"].startswith("test.")
    ]
    con = connect(db_path)
    try:
        con.execute("DELETE FROM raw.dbt_test_results WHERE run_id = ?", [meta["invocation_id"]])
        if rows:
            con.executemany(
                "INSERT INTO raw.dbt_test_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
            )
    finally:
        con.close()
    return {
        "tests": len(rows),
        "pass": sum(r[5] == "pass" for r in rows),
        "run_date": str(run_date),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-results", type=Path, default=RUN_RESULTS)
    parser.add_argument("--db", type=Path, default=get_settings().duckdb_path)
    parser.add_argument(
        "--run-date",
        type=date.fromisoformat,
        default=None,
        help="logical date of the run (defaults to the invocation date)",
    )
    args = parser.parse_args(argv)
    print(record(args.run_results, args.db, args.run_date))
    return 0

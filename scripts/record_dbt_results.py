"""Append the test outcomes of the last dbt invocation (target/run_results.json) to
``raw.dbt_test_results`` so the Data Health view can chart them over time.

Usage::

    python scripts/record_dbt_results.py [--run-date 2026-12-20]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ingestion.config import get_settings  # noqa: E402
from ingestion.load_raw import connect  # noqa: E402

RUN_RESULTS = ROOT / "dbt" / "mandi" / "target" / "run_results.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-results", type=Path, default=RUN_RESULTS)
    parser.add_argument("--db", type=Path, default=get_settings().duckdb_path)
    parser.add_argument(
        "--run-date",
        type=date.fromisoformat,
        default=None,
        help="logical date of the run (defaults to the invocation date)",
    )
    args = parser.parse_args(argv)

    data = json.loads(args.run_results.read_text())
    meta = data["metadata"]
    started = datetime.fromisoformat(meta["generated_at"].replace("Z", "+00:00")).replace(
        tzinfo=None
    )
    run_date = args.run_date or started.date()
    rows = []
    for r in data["results"]:
        uid = r["unique_id"]
        if not uid.startswith("test."):
            continue
        rows.append(
            [
                meta["invocation_id"],
                started,
                run_date,
                uid,
                uid.split(".")[2],
                r["status"],
                r.get("failures"),
                "warn" if r["status"] == "warn" else "error",
            ]
        )
    con = connect(args.db)
    try:
        con.execute("DELETE FROM raw.dbt_test_results WHERE run_id = ?", [meta["invocation_id"]])
        if rows:
            con.executemany(
                "INSERT INTO raw.dbt_test_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
            )
    finally:
        con.close()
    passed = sum(r[5] == "pass" for r in rows)
    print(f"recorded tests={len(rows)} pass={passed} run_date={run_date}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

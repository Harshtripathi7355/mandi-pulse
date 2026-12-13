"""Export the marts the Streamlit app reads to Parquet (app/data/*.parquet).

The app reads only these files (never raw tables), so it can be deployed without the
warehouse: Streamlit Community Cloud just needs the repo + app/data.

Usage::

    python scripts/export_app_data.py [--db data/warehouse/mandi.duckdb] [--out app/data]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ingestion.config import get_settings  # noqa: E402

TABLES = [
    "mart_nearby_better_price",
    "mart_below_msp",
    "mart_price_dispersion",
    "mart_data_health_daily",
    "dim_market",
    "dim_commodity",
]


def export(db_path: Path, out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    # default config: an Airflow worker may already hold a read-write connection in-process
    con = duckdb.connect(str(db_path))
    try:
        for table in TABLES:
            target = (out_dir / f"{table}.parquet").as_posix()
            con.execute(f"copy (select * from marts.{table}) to '{target}' (format parquet)")
            counts[table] = con.execute(f"select count(*) from marts.{table}").fetchone()[0]
        # small daily price series for trend charts (modal price by commodity x state x day)
        target = (out_dir / "price_trend.parquet").as_posix()
        con.execute(
            f"""
            copy (
                select f.arrival_date as date, c.commodity_canonical as commodity,
                       m.state_name as state,
                       median(f.modal_price) as median_modal_price, count(*) as n_markets
                from marts.fct_mandi_price_daily f
                join marts.dim_commodity c using (commodity_sk)
                join marts.dim_market m
                  on f.market_id_canonical = m.market_id_canonical and m.is_current
                where not f.is_price_anomaly
                group by all
            ) to '{target}' (format parquet)
            """
        )
        # last 60 days of dbt test results for the Data Health view
        target = (out_dir / "dbt_test_results.parquet").as_posix()
        con.execute(
            f"copy (select * from raw.dbt_test_results "
            f"where run_date >= current_date - 60) to '{target}' (format parquet)"
        )
    finally:
        con.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=get_settings().duckdb_path)
    parser.add_argument("--out", type=Path, default=ROOT / "app" / "data")
    args = parser.parse_args(argv)
    print(export(args.db, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

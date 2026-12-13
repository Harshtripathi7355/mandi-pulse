# ADR-001: DuckDB as the warehouse (not Postgres)

**Status:** accepted · 2026-12

## Context
The workload is analytical: a few million rows of daily prices, scanned and aggregated by dbt
and read by a dashboard. One person runs it, often on a laptop, sometimes in CI.

## Decision
Use DuckDB (single file, `data/warehouse/mandi.duckdb`) with `dbt-duckdb`.

## Consequences
+ Zero ops: no server, no credentials; CI builds the whole warehouse from fixtures in seconds.
+ Columnar engine: window functions over the full history (30-day medians, dispersion) are fast.
+ Reads/writes Parquet natively, so the app ships as Parquet files without a database.
− One writer at a time. Airflow tasks touching the file must not run concurrently
  (`max_active_runs=1`; dbt writes happen inside one task group). This bit us once in testing:
  a subprocess could not open the file while the Airflow process held it (fixed by doing the
  work in-process).
− No multi-user serving. If that is ever needed: MotherDuck (same SQL) or Postgres.

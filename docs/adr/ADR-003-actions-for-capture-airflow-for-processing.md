# ADR-003: GitHub Actions for capture, Airflow for processing

**Status:** accepted · 2026-12

## Context
The data.gov.in "Current Daily Price" API serves only the current window. A missed day is lost
forever. The owner's laptop is not always on, and Airflow needs a machine.

## Decision
* **Capture** runs in GitHub Actions (`daily_snapshot.yml`, twice a day, 12:47 and 22:13 IST).
  Each run writes the full snapshot as gzip JSON lines + manifest to the orphan branch
  `raw-snapshots` (partition overwrite per ingest date, empty responses never overwrite).
* **Processing** runs in Airflow (`mandi_daily`): sync captures, validate volume, load, entity
  resolution, dbt build (Cosmos), quality gate, export. It can backfill any captured date.

## Consequences
+ History accumulates even when nothing else is running; capture has no dependency on the
  warehouse, so a broken model never costs a day of data.
+ Raw data is versioned in git: every snapshot is a commit, diffable and replayable.
− The repository grows by one compressed snapshot per day (a few MB). If that becomes a
  problem, move the raw zone to object storage (R2/S3/GCS) and keep the manifest in git.
− GitHub cron is best-effort (runs can be delayed); two runs a day reduce the risk of a miss.

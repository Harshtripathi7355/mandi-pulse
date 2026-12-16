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

## Amendment (2026-12-16): capture moved to a machine in India

data.gov.in refuses connections from outside India (docs/capture_from_india.md), so scheduled
runs of `daily_snapshot.yml` on GitHub-hosted runners are skipped unless the repository
variable `MANDI_RUNNER` names an Indian self-hosted runner. Since 2026-12-13 capture runs as a
Windows Task Scheduler job on a laptop in India (`scripts/capture.cmd`), which pushes to the
same `raw-snapshots` branch. The split between capture and processing is unchanged, but the
first consequence above no longer holds: capture now depends on that machine being on, so a
gap goes unnoticed unless something checks. The app's Data health tab therefore shows the
days since the newest daily capture and warns once that passes 2 days.

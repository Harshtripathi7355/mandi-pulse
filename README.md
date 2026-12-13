# mandi-pulse — Mandi Price Intelligence

> Turning Agmarknet's messy, ever-changing mandi price feed into a clean, historical,
> entity-resolved warehouse — and telling a farmer where within 50 km they could get a better price.

**Status:** under active construction (Phase 0–1: daily capture + ingestion). This README is
filled in with real, measured numbers as the phases land — no placeholder metrics.

## Daily capture

The data.gov.in *Current Daily Price* API keeps no history, so a GitHub Actions cron
(`.github/workflows/daily_snapshot.yml`) captures a full snapshot twice a day and commits it to the
orphan branch [`raw-snapshots`](../../tree/raw-snapshots).

It needs one repository secret: `DATA_GOV_IN_API_KEY` (Settings → Secrets and variables → Actions).

## Local quick start

```bash
cp .env.example .env            # put your data.gov.in key in .env
uv venv && source .venv/bin/activate
uv pip install -e ".[dev,dbt,app]"
python -m ingestion.snapshot --max-pages 1   # smoke-test the API
pytest
```

# mandi-pulse · Mandi Price Intelligence

> Agmarknet publishes India's mandi prices every day, and forgets them the next. This project
> captures them daily, builds the history the API does not keep, cleans and entity-resolves it
> into a star schema, and answers two questions for a farmer and an analyst:
> **"Where within 50 km is my crop selling for more?"** and
> **"How much of this crop is trading below MSP, and where?"**

[![ci](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![daily-snapshot](../../actions/workflows/daily_snapshot.yml/badge.svg)](../../actions/workflows/daily_snapshot.yml)

**Status (Dec 2026):** the full pipeline has run end to end on real data: 1 Jan 2024 to
17 Dec 2026, backfilled from the historical data.gov.in resource plus daily captures. See
[Key numbers](#key-numbers).

---

## Architecture

data.gov.in refuses connections from outside India (GitHub-hosted runners included), so the
collector runs on a machine in India; see [docs/capture_from_india.md](docs/capture_from_india.md).

```mermaid
flowchart LR
    A[data.gov.in OGD API<br/>Current Daily Price] -->|cron 2x/day| B[Snapshot collector<br/>machine in India:<br/>scheduled task or self-hosted runner]
    B -->|json.gz + manifest per ingest_date| C[(raw-snapshots branch<br/>raw zone)]
    C --> D[load_raw<br/>DuckDB raw schema]
    D --> ER[Entity resolution<br/>blocking + rapidfuzz + review]
    ER --> D
    S[Seeds: MSP, commodity map,<br/>crop seasons] --> E
    D --> E[dbt: staging → intermediate → marts<br/>SCD2 snapshot, incremental fact]
    E --> Q{dbt tests +<br/>quality gate}
    Q -->|pass| F[(Marts → Parquet)]
    Q -->|hard-rule rows| X[quarantine_prices]
    F --> G[Streamlit app<br/>Kisaan · Analyst · Data health]
    AF[Airflow mandi_daily<br/>Cosmos] -.orchestrates.-> D & ER & E & Q & F
```

| Layer | What | Where |
|---|---|---|
| Raw / bronze | API records exactly as received, never modified | branch `raw-snapshots`: `agmarknet/ingest_date=YYYY-MM-DD/part-000.json.gz` + `_manifest.json`; DuckDB `raw.*` |
| Staging | typed, trimmed, standardised | `stg_agmarknet__prices`, `stg_market_aliases`, `stg_market_geocodes` |
| Intermediate | entity resolution, validation, dedupe, anomaly flag | `int_prices__resolved → __validated → __deduped → __flagged`, `int_markets` |
| Marts | star schema + analysis | `fct_mandi_price_daily`, `dim_market` (SCD2), `dim_commodity`, `dim_date`, `quarantine_prices`, `mart_*` |

Design decisions are recorded as ADRs: [DuckDB](docs/adr/ADR-001-duckdb-over-postgres.md) ·
[quarantine, don't delete](docs/adr/ADR-002-quarantine-instead-of-delete.md) ·
[Actions for capture, Airflow for processing](docs/adr/ADR-003-actions-for-capture-airflow-for-processing.md) ·
[entity resolution](docs/adr/ADR-004-entity-resolution-design.md). Modelling assumptions
(transport cost, MSP mapping, seasons) are in [docs/assumptions.md](docs/assumptions.md).

## Data model

Grain of `fct_mandi_price_daily`: **one row per arrival_date × canonical market × commodity ×
variety × grade** (prices in Rs/quintal).

```
dim_date (date_key, date, day_of_week, month, year, crop_season)
dim_market (market_sk, market_id_canonical, market_name_canonical, district_name, state_name,
            lat, lon, geocode_confidence, valid_from, valid_to, is_current)        ← SCD Type 2
dim_commodity (commodity_sk, commodity_canonical, commodity_group, variety, grade, unit,
               is_msp_crop, msp_crop_key)
fct_mandi_price_daily (price_key, date_key, market_sk, market_id_canonical, commodity_sk,
                       min/max/modal_price, price_spread, is_price_anomaly, dq_flags,
                       ingest_date, source, source_file)                ← incremental, 3-day lookback
quarantine_prices (... + failed_rule, detected_at)
mart_nearby_better_price · mart_below_msp · mart_price_dispersion · mart_data_health_daily
```

## Data quality

| Rule | Type | Action |
|---|---|---|
| price missing / ≤ 0, `min ≤ modal ≤ max` violated, unparseable or future date | hard | → `quarantine_prices` |
| duplicate natural key | hard | dedupe, latest valid capture wins |
| modal 5× above/below trailing 30-day median (commodity × state) | soft | flag + dbt `warn`, excluded from analysis marts |
| staged rows = passed + quarantined | invariant | dbt test (error) |
| capture < 50% of trailing 7-day average | pipeline | Airflow `validate_raw` fails, alert |
| > 10% of a day quarantined | pipeline | Airflow `quality_gate` fails, alert |
| source freshness > 2 days / > 4 days | pipeline | dbt source freshness warn / error |
| unseen market name | info | counted in data health, ER review queue |

## How to run

```bash
cp .env.example .env                 # add DATA_GOV_IN_API_KEY
python -m venv .venv && source .venv/bin/activate
make install                         # Windows: .\tasks.ps1 install

make capture                         # from India only: capture today, push to raw-snapshots
make sync-raw                        # pull the daily captures (branch raw-snapshots)
make build                           # load → entity resolution → dbt build → export
make app                             # Streamlit on http://localhost:8501

make up                              # Airflow on http://localhost:8080 (docker compose)
make test lint e2e                   # unit tests, linters, full pipeline twice on fixtures
```

Other targets: `make ingest` (capture now), `make geocode` (Nominatim, cached, 1 req/s),
`make docs` (dbt docs site), `make backfill`. On Windows every target is available as
`.\tasks.ps1 <target>`.

Entity-resolution workflow: `make er` writes `entity_resolution/output/review_queue.csv`;
copy decided rows (Y/N) into `entity_resolution/review_decisions.csv` and re-run. The queue's
`reason` column says why a pair is there and it is sorted on that: `spelling` pairs come first
because only a decision can merge them, while `qualifier_differs` and `numbering_differs` pairs
(a yard type or a number on one side only) are capped below the auto threshold and stay separate
unless a decision overrules them. To measure
quality, `python -m entity_resolution.evaluate sample` writes ~200 pairs to label and
`python -m entity_resolution.evaluate score` reports precision / recall / F1.

## Testing

* **pytest**: API client (pagination, retries on 429/5xx/transport errors, error envelopes),
  raw-zone idempotency, loader, entity resolution, geocoding cache/fallback, DAG structure and
  task gates.
* **dbt tests**: uniqueness of the grain, relationships, accepted ranges, row conservation,
  hard rules on the fact, anomaly warnings.
* **End to end** (`scripts/e2e_fixtures.sh`, in CI): the whole pipeline runs twice on a
  *synthetic* fixture set with deliberately broken rows and spelling variants; the second run
  must leave the fact table bit-for-bit identical.

## Key numbers

Measured on the real data, full run of 17 Dec 2026 (history 2024-01-01 to 2026-12-17).

| Metric | Value |
|---|---|
| Rows processed | 3,837,636 raw → 3,697,662 in `fct_mandi_price_daily` |
| Days of history captured | 1,082 |
| Raw market names → canonical markets | 7,309 → 4,223 (2,228 pairs queued for human review) |
| Entity-resolution precision / recall / F1 (labelled pairs) | 0.978 / 0.776 / 0.865 at the auto-merge threshold 92 (200 stratified pairs, `entity_resolution/labelled_pairs.csv`); missed merges score 75–92 and go to the review queue |
| dbt models / tests | 17 models · 1 snapshot · 37 data tests (incl. 3 singular) |
| Rows quarantined | 15,938 |
| Markets geocoded (market / district centroid / none) | 2,721 / 1,253 / 249 |
| Pipeline runtime (laptop, full history) | load 4 min · ER 11 s · dbt build 9 min · export 14 s; first geocoding run 41 min (Nominatim 1 req/s, cached after) |

## Limitations

* History starts on 1 Jan 2024 (backfilled from the historical data.gov.in resource); earlier
  years are not loaded.
* "Net gain" uses an approximate, sourced transport cost of Rs 0.7 per quintal per km (docs/assumptions.md); loading, mandi fees and the return trip are not included.
* Below-MSP is an indicator: MSP is defined for FAQ grade, mandi trades include all qualities.
* Geocoding with Nominatim is approximate; markets that fall back to the district centroid are
  marked `geocode_confidence = district_centroid`.

## Data sources & attribution

* Agmarknet daily prices – Directorate of Marketing & Inspection, via
  [data.gov.in](https://data.gov.in) (Government Open Data License – India).
* Minimum Support Prices – CACP / PIB press releases.
* Geocoding and map tiles – © OpenStreetMap contributors (Nominatim, used within its usage policy).

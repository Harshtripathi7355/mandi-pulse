# mandi-pulse · Mandi Price Intelligence

> Agmarknet publishes India's mandi prices every day, and forgets them the next. This project
> captures them daily, builds the history the API does not keep, cleans and entity-resolves it
> into a star schema, and answers two questions for a farmer and an analyst:
> **"Where within 50 km is my crop selling for more?"** and
> **"How much of this crop is trading below MSP, and where?"**

[![ci](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![daily-snapshot](../../actions/workflows/daily_snapshot.yml/badge.svg)](../../actions/workflows/daily_snapshot.yml)

**Status (Dec 2026):** the full pipeline is built and tested end to end on synthetic fixtures,
and has run on the real data: almost three years of history (Jan 2024 to Dec 2026) backfilled
from the historical data.gov.in resource, plus the daily captures. The numbers in
[Key numbers](#key-numbers) come from that real run.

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
| no daily capture for more than 2 days | app | Data health tab shows a red warning |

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

Entity-resolution workflow: `make er` writes `entity_resolution/output/review_queue.csv`
(spelling variants first; `reason` says why a pair was not merged automatically);
copy decided rows (Y/N) into `entity_resolution/review_decisions.csv` and re-run. Markets whose
district was renamed or split are linked automatically (ADR-004); to undo one such link, add a
row with `district` set to `<district a>|<district b>` (no spaces around `|`) and decision `N`. To measure
quality, `python -m entity_resolution.evaluate sample` writes ~200 pairs to label and
`python -m entity_resolution.evaluate score` reports precision / recall / F1.

## Testing

* **pytest**: API client (pagination, retries on 429/5xx/transport errors, error envelopes),
  raw-zone idempotency, loader, entity resolution, geocoding cache/fallback, DAG structure and
  task gates, and the app's capture-age and test-run checks.
* **dbt tests**: uniqueness of the grain, relationships, accepted ranges, row conservation,
  hard rules on the fact, anomaly warnings.
* **End to end** (`scripts/e2e_fixtures.sh`, in CI): the whole pipeline runs twice on a
  *synthetic* fixture set with deliberately broken rows and spelling variants; the second run
  must leave the fact table bit-for-bit identical.

## Key numbers

Measured from real data on 2026-12-16 (raw zone: 1,077 backfilled days for 8 crops plus the
first daily capture). Details in [docs/data_profile.md](docs/data_profile.md).

| Metric | Value |
|---|---|
| Rows processed | 3,811,411 raw rows → 3,660,009 fact rows (135,464 duplicates collapsed) |
| Days of history captured | 1,078 (2024-01-01 to 2026-12-13) |
| Raw market names → canonical markets | 7,164 → 3,785 (47% fewer), 2,171 pairs waiting for review |
| Entity-resolution precision / recall / F1 (labelled pairs) | – (needs the ~200 hand-labelled pairs) |
| dbt models / tests | 17 models · 1 snapshot · 38 data tests (incl. 4 singular) |
| Rows quarantined | 15,938 (0.42%): 13,946 `min ≤ modal ≤ max` violated, 1,992 price ≤ 0 |
| Markets with coordinates | 2,043 of 3,785 (1,488 market level, 555 district centroid) |
| Pipeline runtime | 3 min 20 s for a full rebuild (`make build`, 4-core cloud VM) |

## Limitations

* History before 2024-01-01, and crops outside the 8 backfilled ones before the first daily
  capture (2026-12-13), is not loaded yet.
* Capture depends on one laptop in India being on. Days it misses are lost for good; the Data
  health tab warns once no daily capture has arrived for more than 2 days.
* 1,742 canonical markets have no coordinates yet (run `make geocode` from a machine that can
  reach Nominatim), so they are missing from the "nearby" comparison.
* "Net gain" uses one transport cost for everyone, Rs 0.7 per quintal per km, sourced but
  approximate: published figures for short farm trips run from about Rs 0.55 to Rs 3.6
  (docs/assumptions.md). The Kisaan view also shows the break-even cost, above which the
  trip stops paying.
* Below-MSP is an indicator: MSP is defined for FAQ grade, mandi trades include all qualities.
* Geocoding with Nominatim is approximate; markets that fall back to the district centroid are
  marked `geocode_confidence = district_centroid`.

## Data sources & attribution

* Agmarknet prices – Directorate of Marketing & Inspection, via [data.gov.in](https://data.gov.in),
  licensed under the [Government Open Data License – India](https://data.gov.in/government-open-data-license-india)
  (GODL-India). Resources used: "Current Daily Price of Various Commodities from Various
  Markets (Mandi)", https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070, and
  "Variety-wise Daily Market Prices Data of Commodity",
  https://api.data.gov.in/resource/35985678-0d79-46b4-9ed6-6f13308a1d24.
* Minimum Support Prices – CACP / PIB press releases.
* Geocoding and map tiles – © OpenStreetMap contributors (Nominatim, used within its usage policy).

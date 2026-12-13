# mandi-pulse tasks. Windows without make: use .\tasks.ps1 <target> (same names).
PY      ?= python
DATE    ?= $(shell $(PY) -c "from ingestion.snapshot import today_ist; print(today_ist())")
DBT_DIR := dbt/mandi
export MANDI_DUCKDB_PATH ?= $(CURDIR)/data/warehouse/mandi.duckdb

.PHONY: help install sync-raw capture ingest load er geocode reference dbt export build backfill test \
        lint e2e fixtures app docs up down clean

help:            ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install:         ## install everything into the active venv
	$(PY) -m pip install -e ".[dev,dbt,app]"
	pre-commit install

sync-raw:        ## pull the GitHub Actions captures (branch raw-snapshots) into data/raw
	@if [ -d data/raw/.git ]; then git -C data/raw pull --ff-only origin raw-snapshots; \
	else git clone --depth 1 --branch raw-snapshots $$(git remote get-url origin) data/raw; fi

capture:         ## capture today from India and push it to the raw-snapshots branch
	$(PY) scripts/capture_push.py

ingest:          ## capture the API now for DATE (default: today IST) and load it
	$(PY) -m ingestion.snapshot --date $(DATE)
	$(PY) -m ingestion.load_raw --date $(DATE)

load:            ## (re)load every raw partition into DuckDB
	$(PY) -m ingestion.load_raw

er:              ## entity resolution -> entity_resolution/output/
	$(PY) -m entity_resolution.match_markets

geocode:         ## geocode canonical markets (Nominatim, cached, 1 req/s)
	$(PY) -m entity_resolution.geocode

reference:       ## load ER aliases + geocodes into DuckDB
	$(PY) -m ingestion.load_reference

dbt:             ## dbt deps + build, record test results, refresh the health mart
	cd $(DBT_DIR) && dbt deps --profiles-dir . && dbt build --profiles-dir .
	$(PY) scripts/record_dbt_results.py
	cd $(DBT_DIR) && dbt run --profiles-dir . --select mart_data_health_daily

export:          ## export marts to app/data/*.parquet for the Streamlit app
	$(PY) scripts/export_app_data.py

build: load er reference dbt export  ## full local rebuild from the raw zone

backfill: sync-raw build  ## pull all captures and rebuild everything (idempotent)

test:            ## unit tests
	$(PY) -m pytest

lint:            ## ruff + sqlfluff
	ruff check . && ruff format --check . && sqlfluff lint $(DBT_DIR)/models $(DBT_DIR)/tests

e2e:             ## full pipeline twice on synthetic fixtures (idempotency check)
	./scripts/e2e_fixtures.sh

fixtures:        ## regenerate the synthetic CI fixtures
	$(PY) scripts/make_fixtures.py

app:             ## run the Streamlit app
	streamlit run app/streamlit_app.py

docs:            ## dbt docs site
	cd $(DBT_DIR) && dbt docs generate --profiles-dir . && dbt docs serve --profiles-dir .

up:              ## start local Airflow (docker compose)
	docker compose up -d --build

down:            ## stop local Airflow
	docker compose down

clean:           ## remove dbt build outputs and CI scratch data (keeps data/raw and the warehouse)
	rm -rf dbt/mandi/target dbt/mandi/dbt_packages data/ci

#!/usr/bin/env bash
# End-to-end run of the whole pipeline on the SYNTHETIC fixtures (used by CI).
# load raw -> entity resolution -> reference tables -> dbt build -> record tests -> health mart,
# then runs everything a second time and checks the fact table did not change (idempotency).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CI_DIR="$ROOT/data/ci"
export MANDI_DUCKDB_PATH="$CI_DIR/mandi_ci.duckdb"
export DBT_TARGET=ci
PY="${PYTHON:-python}"

rm -rf "$CI_DIR" && mkdir -p "$CI_DIR"
cd "$ROOT"

run_once() {
  "$PY" -m ingestion.load_raw --raw-dir tests/fixtures/raw --db "$MANDI_DUCKDB_PATH"
  "$PY" -m entity_resolution.match_markets --db "$MANDI_DUCKDB_PATH" --out-dir "$CI_DIR/er" \
      --decisions tests/fixtures/review_decisions.csv
  "$PY" -m ingestion.load_reference --db "$MANDI_DUCKDB_PATH" \
      --aliases "$CI_DIR/er/market_aliases.csv" --geocodes tests/fixtures/market_geocodes.csv
  (cd dbt/mandi && dbt deps --profiles-dir . >/dev/null && dbt build --profiles-dir .)
  "$PY" scripts/record_dbt_results.py --db "$MANDI_DUCKDB_PATH" --run-date 2026-12-06
  (cd dbt/mandi && dbt run --profiles-dir . --select mart_data_health_daily)
}

fact_fingerprint() {
  "$PY" - <<'PY'
import duckdb, os
c = duckdb.connect(os.environ["MANDI_DUCKDB_PATH"], read_only=True)
print(c.execute("select count(*), sum(hash(price_key, modal_price)) from marts.fct_mandi_price_daily").fetchone())
PY
}

run_once
first=$(fact_fingerprint)
run_once
second=$(fact_fingerprint)
echo "fact fingerprint run1=$first run2=$second"
if [ "$first" != "$second" ]; then
  echo "::error::pipeline is not idempotent (fact table changed on re-run)"; exit 1
fi
"$PY" - <<'PY'
import duckdb, os
c = duckdb.connect(os.environ["MANDI_DUCKDB_PATH"], read_only=True)
q = c.execute("select count(*) from marts.quarantine_prices").fetchone()[0]
h = c.execute("select tests_passed, tests_failed from marts.mart_data_health_daily where ingest_date = date '2026-12-06'").fetchone()
assert q == 4, f"expected the 4 seeded bad rows in quarantine, got {q}"
assert h[0] and h[0] > 0 and h[1] == 0, f"health mart test counts look wrong: {h}"
print(f"OK quarantine={q} tests_passed={h[0]} tests_failed={h[1]}")
PY

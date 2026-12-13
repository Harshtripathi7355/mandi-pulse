# ADR-002: Quarantine bad rows instead of deleting them

**Status:** accepted · 2026-12

## Context
Agmarknet data has rows with min > max, zero prices, missing modal prices and unparseable
dates, plus genuine-looking typos (Rs 24,250 instead of 2,425).

## Decision
* **Hard rules** (missing/zero price, `min <= modal <= max`, unparseable or future date) route the
  row to `marts.quarantine_prices` with `failed_rule` and `detected_at`. It never enters the fact.
* **Soft rule** (modal > 5x or < 1/5 of the trailing 30-day commodity x state median) keeps the
  row in the fact with `dq_flags='anomaly_vs_30d_median'`, raises a dbt `warn`, and the analysis
  marts exclude flagged rows.
* Validation happens **before** dedupe, so a bad re-capture can never replace an earlier good row.
* A singular test asserts row conservation: staged = passed + quarantined.

## Consequences
+ Nothing is lost; every number traces back to a raw file (`source_file`) and can be replayed.
+ Quarantine volume is a health metric (Data Health view, `quality_gate` > 10% fails the DAG).
− Soft-flagged rows need occasional human review; the first day of a commodity x state has no
  median, so the anomaly rule cannot fire there.

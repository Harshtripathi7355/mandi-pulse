"""Pure helpers behind the app's Data health tab (kept apart from Streamlit so they can be tested).

* ``capture_age``: how old the newest *daily* capture is. The API keeps no history, so every day
  without a capture is lost for good; the app warns once the gap passes ``max_age_days``.
* ``latest_test_run``: pass / warn / fail counts of the newest dbt run, whatever day it ran on.
  (The health mart joins test results on ingest date, so a rebuild on a later day than the last
  capture would otherwise show no results at all.)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

DAILY_SOURCE = "agmarknet"
MAX_CAPTURE_AGE_DAYS = 2


@dataclass(frozen=True)
class CaptureAge:
    latest: date | None
    age_days: int | None
    stale: bool


@dataclass(frozen=True)
class TestRun:
    run_date: date
    passed: int
    warned: int
    failed: int

    @property
    def total(self) -> int:
        return self.passed + self.warned + self.failed


def capture_age(
    health: pd.DataFrame,
    today: date,
    source: str = DAILY_SOURCE,
    max_age_days: int = MAX_CAPTURE_AGE_DAYS,
) -> CaptureAge:
    """Age in days of the newest successful capture from ``source`` (backfills don't count)."""
    if health.empty or "source" not in health:
        return CaptureAge(None, None, True)
    rows = health[health["source"] == source]
    if "capture_status" in rows:
        rows = rows[rows["capture_status"] == "success"]
    if rows.empty:
        return CaptureAge(None, None, True)
    latest = pd.to_datetime(rows["ingest_date"]).max().date()
    age = (today - latest).days
    return CaptureAge(latest, age, age > max_age_days)


def latest_test_run(tests: pd.DataFrame) -> TestRun | None:
    """Counts for the newest dbt run in ``dbt_test_results`` (one row per test per run)."""
    if tests.empty:
        return None
    run = tests[tests["run_started_at"] == tests["run_started_at"].max()]
    status = run["status"].str.lower()
    return TestRun(
        run_date=pd.to_datetime(run["run_started_at"].max()).date(),
        passed=int((status == "pass").sum()),
        warned=int((status == "warn").sum()),
        failed=int(status.isin(["fail", "error"]).sum()),
    )

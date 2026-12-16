import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from health_checks import capture_age, latest_test_run  # noqa: E402


def _health(rows):
    return pd.DataFrame(rows, columns=["ingest_date", "source", "capture_status"])


def test_capture_age_ignores_backfill_and_failed_captures():
    h = _health(
        [
            ("2026-12-13", "agmarknet", "success"),
            ("2026-12-14", "agmarknet", "empty"),
            ("2026-12-15", "backfill_variety", "success"),
        ]
    )
    a = capture_age(h, today=date(2026, 12, 16))
    assert a.latest == date(2026, 12, 13)
    assert a.age_days == 3
    assert a.stale


def test_capture_age_fresh_within_limit():
    h = _health([("2026-12-15", "agmarknet", "success")])
    a = capture_age(h, today=date(2026, 12, 16))
    assert (a.age_days, a.stale) == (1, False)
    assert capture_age(h, today=date(2026, 12, 17)).stale is False
    assert capture_age(h, today=date(2026, 12, 18)).stale is True


def test_capture_age_with_no_daily_capture_is_stale():
    a = capture_age(_health([("2026-12-15", "backfill_variety", "success")]), date(2026, 12, 16))
    assert a == (a.__class__(None, None, True))
    assert capture_age(pd.DataFrame(), date(2026, 12, 16)).stale


def test_latest_test_run_uses_newest_run_only():
    t = pd.DataFrame(
        {
            "run_started_at": [datetime(2026, 12, 13, 9)] * 2 + [datetime(2026, 12, 16, 15)] * 4,
            "status": ["fail", "pass", "pass", "pass", "warn", "error"],
        }
    )
    r = latest_test_run(t)
    assert r.run_date == date(2026, 12, 16)
    assert (r.passed, r.warned, r.failed, r.total) == (2, 1, 1, 4)
    assert latest_test_run(pd.DataFrame()) is None

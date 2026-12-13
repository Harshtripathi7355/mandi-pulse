from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

DAGS_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def dag():
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAGS_DIR), include_examples=False)
    assert bag.import_errors == {}, bag.import_errors
    return bag.get_dag("mandi_daily")


def test_structure(dag):
    ids = set(dag.task_ids)
    for expected in [
        "check_api_health",
        "sync_raw_snapshots",
        "extract_snapshot",
        "validate_raw",
        "load_raw",
        "resolve_entities",
        "record_dbt_results",
        "refresh_health_mart",
        "quality_gate",
        "export_app_data",
        "notify_success",
    ]:
        assert expected in ids
    assert any(i.startswith("dbt_build") for i in ids)
    assert dag.catchup is False
    assert dag.max_active_runs == 1


def test_order(dag):
    def down(task_id):
        return dag.get_task(task_id).get_flat_relative_ids(upstream=False)

    assert "load_raw" in down("validate_raw")
    assert "quality_gate" in down("load_raw")
    assert "notify_success" in down("quality_gate")
    assert dag.get_task("extract_snapshot").trigger_rule == "all_done"


def test_default_args(dag):
    t = dag.get_task("load_raw")
    assert t.retries == 3
    assert t.retry_exponential_backoff
    assert t.on_failure_callback


# ---------------------------------------------------------------- task callables
@pytest.fixture
def raw_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MANDI_DATA_DIR", str(tmp_path))
    import mandi_tasks

    from ingestion.raw_zone import write_partition

    def write(d: str, rows: int):
        recs = [{"state": "S", "market": str(i)} for i in range(rows)]
        write_partition(
            tmp_path / "raw",
            "agmarknet",
            date.fromisoformat(d),
            recs,
            {"ingest_date": d, "status": "success"},
        )

    monkeypatch.setattr(mandi_tasks, "MIN_ROWS", 10)
    return write


def test_validate_raw_passes_and_detects_volume_drop(raw_env):
    import mandi_tasks

    for day in range(1, 8):
        raw_env(f"2026-12-0{day}", 100)
    raw_env("2026-12-08", 95)
    raw_env("2026-12-09", 40)
    assert mandi_tasks.validate_raw("2026-12-08")["rows"] == 95
    with pytest.raises(mandi_tasks.DataQualityError, match="7-day average"):
        mandi_tasks.validate_raw("2026-12-09")


def test_validate_raw_missing_partition(raw_env):
    import mandi_tasks

    with pytest.raises(mandi_tasks.DataQualityError, match="no raw partition"):
        mandi_tasks.validate_raw("2026-12-01")


def test_extract_past_date_without_capture_fails_clearly(raw_env):
    import mandi_tasks

    with pytest.raises(mandi_tasks.DataQualityError, match="capture is lost"):
        mandi_tasks.extract_snapshot("2020-01-01")


def test_extract_skips_when_collector_already_captured(raw_env):
    import mandi_tasks

    raw_env("2026-12-05", 50)
    assert "partition exists" in mandi_tasks.extract_snapshot("2026-12-05")


def test_telegram_is_optional(monkeypatch):
    import mandi_tasks

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert mandi_tasks.send_telegram("hello") is False

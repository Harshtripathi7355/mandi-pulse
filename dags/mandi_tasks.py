"""Task callables for the mandi_daily DAG (kept out of the DAG file so they are unit-testable).

Every callable takes the run's *logical date* (``ds``) – never ``datetime.now()`` – so reruns
and backfills of a past date behave exactly like the original run.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)

REPO_DIR = Path(os.environ.get("MANDI_REPO_DIR", Path(__file__).resolve().parent.parent))
SOURCE = "agmarknet"
MIN_ROWS = int(os.environ.get("MANDI_MIN_ROWS", "100"))
VOLUME_DROP_RATIO = float(os.environ.get("MANDI_VOLUME_DROP_RATIO", "0.5"))
MAX_QUARANTINE_PCT = float(os.environ.get("MANDI_MAX_QUARANTINE_PCT", "10"))


class DataQualityError(RuntimeError):
    """Raised for data problems; retrying will not help (mapped to AirflowFailException)."""


def _settings():
    from ingestion.config import get_settings

    return get_settings()


def raw_dir() -> Path:
    return _settings().raw_dir


def db_path() -> Path:
    return _settings().duckdb_path


# --------------------------------------------------------------------------- capture
def check_api_health() -> dict:
    """One-record request: proves the key works and the API is up."""
    from ingestion.agmarknet_client import AgmarknetClient

    with AgmarknetClient(_settings().api_key, page_size=1, max_attempts=3) as client:
        page = client.fetch_page(0, limit=1)
    info = {"total": page.get("total"), "updated": page.get("updated")}
    log.info("API healthy: %s", info)
    return info


def sync_raw_snapshots() -> str:
    """Pull the always-on GitHub Actions captures (branch raw-snapshots) into the raw zone."""
    target = raw_dir()
    if target.exists() and any(target.iterdir()) and not (target / ".git").exists():
        msg = f"{target} holds local captures (not a raw-snapshots checkout); sync skipped"
        log.warning(msg)
        return msg
    remote = (
        os.environ.get("MANDI_GIT_REMOTE")
        or subprocess.run(
            ["git", "-C", str(REPO_DIR), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    if (target / ".git").exists():
        cmd = ["git", "-C", str(target), "pull", "--ff-only", "origin", "raw-snapshots"]
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["git", "clone", "--depth", "1", "--branch", "raw-snapshots", remote, str(target)]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"git failed: {out.stderr[-500:]}")
    return out.stdout[-500:]


def extract_snapshot(ds: str) -> str:
    """Capture the API for ``ds`` unless the GitHub Actions collector already did.

    The API only serves the current window, so a capture is only attempted when ``ds`` is the
    current IST date; for past dates (backfills) the partition must already exist.
    """
    from ingestion.raw_zone import partition_dir
    from ingestion.snapshot import run_snapshot, today_ist

    d = date.fromisoformat(ds)
    part = partition_dir(raw_dir(), SOURCE, d)
    if (part / "_manifest.json").exists():
        return f"partition exists ({part.name}), captured by the always-on collector"
    if d != today_ist():
        raise DataQualityError(
            f"no snapshot for {ds} and the API cannot serve past dates – the capture is lost"
        )
    code, manifest = run_snapshot(api_key=_settings().api_key, raw_dir=raw_dir(), ingest_date=d)
    if code != 0:
        raise RuntimeError(f"snapshot failed: status={manifest['status']}")
    return f"captured rows={manifest['profile']}"


def validate_raw(ds: str) -> dict:
    """Pipeline-level gate on volume: absolute minimum, and >= 50% of the trailing 7-day mean."""
    from ingestion.raw_zone import list_partitions, read_manifest

    parts = {p.name.split("=", 1)[1]: read_manifest(p) for p in list_partitions(raw_dir(), SOURCE)}
    if ds not in parts:
        raise DataQualityError(f"no raw partition for {ds}")
    rows = int(parts[ds]["rows"])
    previous = [int(m["rows"]) for d, m in sorted(parts.items()) if d < ds][-7:]
    avg = sum(previous) / len(previous) if previous else None
    result = {"rows": rows, "prev_7d_avg": avg, "status": parts[ds].get("status")}
    log.info("raw volume check: %s", result)
    if rows < MIN_ROWS:
        raise DataQualityError(f"only {rows} rows (< {MIN_ROWS})")
    if avg and rows < VOLUME_DROP_RATIO * avg:
        raise DataQualityError(
            f"API returned {rows} rows, < {VOLUME_DROP_RATIO:.0%} of the 7-day average {avg:.0f}"
        )
    return result


# --------------------------------------------------------------------------- load / ER
def load_raw(ds: str) -> int:
    from ingestion.load_raw import load_all

    return load_all(db_path(), raw_dir(), sources=[SOURCE], only_date=date.fromisoformat(ds))


def resolve_entities() -> dict:
    from entity_resolution.match_markets import OUTPUT_DIR
    from entity_resolution.match_markets import main as match_main
    from ingestion.load_reference import load_reference

    match_main(["--db", str(db_path())])
    return load_reference(
        db_path(), OUTPUT_DIR / "market_aliases.csv", OUTPUT_DIR / "market_geocodes.csv"
    )


# --------------------------------------------------------------------------- gates
def quality_gate(ds: str) -> dict:
    """After dbt: fail the run if too much of today's capture was quarantined."""
    import duckdb

    con = duckdb.connect(str(db_path()))  # same config as other in-process connections
    try:
        row = con.execute(
            "select rows_ingested, rows_quarantined, pct_quarantined, freshness_lag_days "
            "from marts.mart_data_health_daily where ingest_date = ?",
            [date.fromisoformat(ds)],
        ).fetchone()
    finally:
        con.close()
    if row is None:
        raise DataQualityError(f"no data-health row for {ds}")
    result = dict(
        zip(["rows", "quarantined", "pct_quarantined", "freshness_lag_days"], row, strict=True)
    )
    log.info("quality gate: %s", result)
    if (result["pct_quarantined"] or 0) > MAX_QUARANTINE_PCT:
        raise DataQualityError(f"{result['pct_quarantined']}% quarantined > {MAX_QUARANTINE_PCT}%")
    return result


def record_dbt_results(ds: str) -> dict:
    """In-process (not a subprocess): the DuckDB file may only be opened by one process."""
    from ingestion.dbt_results import RUN_RESULTS, record

    run_results = Path(os.environ.get("MANDI_DBT_RUN_RESULTS", RUN_RESULTS))
    if not run_results.exists():
        raise RuntimeError(f"{run_results} not found – did dbt run?")
    return record(run_results, db_path(), date.fromisoformat(ds))


def refresh_health_mart() -> None:
    """Rebuild mart_data_health_daily after test results were recorded.

    Uses dbt's in-process runner: a separate dbt process could not open the DuckDB file while
    this worker holds it (single-writer)."""
    from dbt.cli.main import dbtRunner

    dbt_dir = REPO_DIR / "dbt" / "mandi"
    os.environ.setdefault("MANDI_DUCKDB_PATH", str(db_path()))
    res = dbtRunner().invoke(
        [
            "run",
            "--select",
            "mart_data_health_daily",
            "--project-dir",
            str(dbt_dir),
            "--profiles-dir",
            str(dbt_dir),
        ]
    )
    if not res.success:
        raise RuntimeError(f"dbt run failed: {res.exception}")


def export_app_data() -> dict:
    """Write the marts the Streamlit app reads to Parquet (app/data/)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "export_app_data", REPO_DIR / "scripts" / "export_app_data.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.export(db_path(), REPO_DIR / "app" / "data")


# --------------------------------------------------------------------------- alerts
def send_telegram(text: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.info("Telegram not configured; alert: %s", text)
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 - fixed https host
        return json.load(resp).get("ok", False)


def on_failure_callback(context) -> None:
    ti = context.get("task_instance")
    send_telegram(
        f"❌ mandi_daily failed\ntask: {getattr(ti, 'task_id', '?')}\n"
        f"date: {context.get('ds')}\nerror: {str(context.get('exception'))[:500]}\n"
        f"log: {getattr(ti, 'log_url', '')}"
    )


def notify_success(ds: str, **context) -> None:
    gate = context["ti"].xcom_pull(task_ids="quality_gate") or {}
    send_telegram(f"✅ mandi_daily {ds} ok – {gate}")

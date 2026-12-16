"""mandi_daily: process one day of Agmarknet captures end to end.

    check_api_health ─┐
    sync_raw_snapshots ┴─> extract_snapshot -> validate_raw -> load_raw -> resolve_entities
        -> dbt_build (Cosmos task group: seeds, snapshot, models, tests)
        -> record_dbt_results -> refresh_health_mart -> quality_gate -> export_app_data
        -> notify_success

Capture is split from processing (ADR-003): a scheduled job on a machine in India (or an
Indian self-hosted Actions runner) pushes captures to the raw-snapshots branch; this DAG pulls
those captures and does everything else, including
idempotent backfills (`airflow dags backfill mandi_daily -s 2026-12-01 -e 2026-12-10`).
"""

from __future__ import annotations

import functools
import os
from datetime import timedelta

import mandi_tasks as t
import pendulum
from airflow.exceptions import AirflowFailException
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator

from airflow import DAG

REPO_DIR = t.REPO_DIR
DBT_DIR = REPO_DIR / "dbt" / "mandi"
IST = pendulum.timezone("Asia/Kolkata")


def _gate(fn):
    """Data problems should fail fast without retries; everything else may retry."""

    @functools.wraps(fn)  # keeps fn's signature so Airflow only passes the kwargs it accepts
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except t.DataQualityError as exc:
            raise AirflowFailException(str(exc)) from exc

    return wrapper


default_args = {
    "owner": "mandi-pulse",
    "retries": int(os.environ.get("MANDI_TASK_RETRIES", "3")),
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=30),
    "execution_timeout": timedelta(minutes=45),
    "on_failure_callback": t.on_failure_callback,
}

with DAG(
    dag_id="mandi_daily",
    description="Agmarknet mandi prices: capture check, load, entity resolution, dbt, gates",
    # 23:30 IST, after the evening capture
    schedule="30 23 * * *",
    # early enough that backfills of any captured date are possible; catchup stays off
    start_date=pendulum.datetime(2026, 12, 1, tz=IST),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    dagrun_timeout=timedelta(hours=3),
    tags=["mandi", "dbt", "duckdb"],
    doc_md=__doc__,
) as dag:
    check_api_health = PythonOperator(
        task_id="check_api_health", python_callable=t.check_api_health
    )
    sync_raw = PythonOperator(task_id="sync_raw_snapshots", python_callable=t.sync_raw_snapshots)
    extract = PythonOperator(
        task_id="extract_snapshot",
        python_callable=_gate(t.extract_snapshot),
        op_kwargs={"ds": "{{ ds }}"},
    )
    validate = PythonOperator(
        task_id="validate_raw", python_callable=_gate(t.validate_raw), op_kwargs={"ds": "{{ ds }}"}
    )
    load = PythonOperator(
        task_id="load_raw", python_callable=t.load_raw, op_kwargs={"ds": "{{ ds }}"}
    )
    resolve = PythonOperator(task_id="resolve_entities", python_callable=t.resolve_entities)

    dbt_env = {"MANDI_DUCKDB_PATH": str(t.db_path()), "DBT_TARGET": "dev"}
    # Cosmos' DatasetAlias outlets break task completion on Airflow 2.10 ("Can't flush None
    # value found in collection DatasetModel.aliases"); this DAG does not use datasets.
    os.environ.setdefault("AIRFLOW__COSMOS__ENABLE_DATASET_ALIAS", "False")
    try:
        from cosmos import DbtTaskGroup, ExecutionConfig, ProfileConfig, ProjectConfig, RenderConfig
        from cosmos.constants import TestBehavior

        dbt_build = DbtTaskGroup(
            group_id="dbt_build",
            project_config=ProjectConfig(DBT_DIR, env_vars=dbt_env, install_dbt_deps=True),
            profile_config=ProfileConfig(
                profile_name="mandi",
                target_name="dev",
                profiles_yml_filepath=DBT_DIR / "profiles.yml",
            ),
            execution_config=ExecutionConfig(
                dbt_executable_path=os.environ.get("DBT_EXECUTABLE", "dbt")
            ),
            # each model runs, then its tests: a failing test stops everything downstream
            render_config=RenderConfig(
                test_behavior=TestBehavior.AFTER_EACH,
                # tests reading several models (e.g. row-conservation) run after all parents
                should_detach_multiple_parents_tests=True,
            ),
            # dataset emission is not used and breaks `airflow dags test` on Airflow 2.10
            operator_args={"install_deps": True, "emit_datasets": False},
            default_args={"retries": min(1, default_args["retries"])},
        )
    except ImportError:  # Cosmos not installed: one BashOperator fallback
        dbt_build = BashOperator(
            task_id="dbt_build",
            bash_command=f"cd {DBT_DIR} && dbt deps --profiles-dir . && dbt build --profiles-dir .",
            env={**dbt_env, "PATH": os.environ.get("PATH", "")},
        )

    record = PythonOperator(
        task_id="record_dbt_results",
        python_callable=t.record_dbt_results,
        op_kwargs={"ds": "{{ ds }}"},
        trigger_rule="all_done",
    )
    refresh_health = PythonOperator(
        task_id="refresh_health_mart", python_callable=t.refresh_health_mart
    )
    gate = PythonOperator(
        task_id="quality_gate", python_callable=_gate(t.quality_gate), op_kwargs={"ds": "{{ ds }}"}
    )
    export = PythonOperator(task_id="export_app_data", python_callable=t.export_app_data)
    notify = PythonOperator(
        task_id="notify_success", python_callable=t.notify_success, op_kwargs={"ds": "{{ ds }}"}
    )

    [check_api_health, sync_raw] >> extract >> validate >> load >> resolve >> dbt_build
    dbt_build >> record >> refresh_health >> gate >> export >> notify

    # the API only matters when capturing today: a backfill of a past date must still run when
    # the API is down, so extract runs once both upstreams finish (it fails itself if it needs
    # the API and cannot reach it)
    extract.trigger_rule = "all_done"

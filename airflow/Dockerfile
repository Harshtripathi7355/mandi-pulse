# Airflow image with the project, dbt-duckdb and astronomer-cosmos installed.
FROM apache/airflow:2.10.5-python3.12

USER root
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
USER airflow

COPY --chown=airflow:root pyproject.toml README.md /opt/mandi-pulse/
COPY --chown=airflow:root ingestion /opt/mandi-pulse/ingestion
COPY --chown=airflow:root entity_resolution /opt/mandi-pulse/entity_resolution
COPY --chown=airflow:root app /opt/mandi-pulse/app

ARG AIRFLOW_VERSION=2.10.5
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" "astronomer-cosmos>=1.9,<2" \
      --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.12.txt" \
 && pip install --no-cache-dir -e "/opt/mandi-pulse[dbt]"

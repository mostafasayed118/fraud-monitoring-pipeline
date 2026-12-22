"""Airflow DAG for the Fraud Monitoring hourly batch (step 3).

Scheduling only: each task calls one independently proven pipeline phase in
scripts/run_batch.py. The DAG replays one simulation day per run by default
through the FRAUD_DAYS environment variable. Airflow itself is not installed
in this repo; this file is syntax-checked in CI.
"""
import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

PROJECT_DIR = os.environ.get("FRAUD_PROJECT_DIR", "/opt/fraud-monitoring-project")
DAYS = os.environ.get("FRAUD_DAYS", "30")


def phase_task(task_id, phase):
    return BashOperator(
        task_id=task_id,
        bash_command=(
            f"cd {PROJECT_DIR} && python3 scripts/run_batch.py "
            f"--days {DAYS} --phase {phase}"
        ),
    )


with DAG(
    dag_id="fraud_monitoring_hourly_batch",
    description="PaySim hourly replay: ingest, transform, score, select, DQ",
    schedule="@hourly",
    start_date=datetime(2027, 1, 1),
    catchup=False,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["fraud-monitoring"],
) as dag:
    ingest = phase_task("ingest", "ingest")
    transform = phase_task("transform", "transform")
    score = phase_task("score", "score")
    select = phase_task("select", "select")
    dq = BashOperator(
        task_id="dq_tests",
        bash_command=f"cd {PROJECT_DIR} && python3 scripts/dq_tests.py",
    )
    ingest >> transform >> score >> select >> dq

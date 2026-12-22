# Fraud Monitoring Pipeline

Hourly batch fraud monitoring on PaySim transaction data: a Bronze, Silver
and Gold pipeline in PostgreSQL with dbt transformations and tests, three
explainable risk signals combined into one ranked alert queue, and a Power BI
reporting kit. Built as a data engineering and analytics portfolio project
for payments and fintech roles.

Status: steps 0 to 4 complete, publishable v1. A model, a Microsoft Fabric
showcase and optional streaming are documented as later steps, not required
for v1 to stand on its own.

![Alert operations dashboard](docs/images/dashboard.svg)

## Outcome

On the held-out test period (days 26 to 30), the three-signal rules score
reaches **70.80% precision and 26.66% recall** at a budget of 100 alerts per
day (354 of 1,328 fraud cases), and **21.40% precision and 40.29% recall**
at 500 per day, beating amount-only and random baselines at the same
budgets. The pipeline behind it runs 720 hourly batches over 6,362,348 rows
with exact reconciliation, a rerun that inserts 0 rows, data quality tests
at 18 of 18, and dbt at 43 of 43. The full story, including where the rules
lose to amount-only, is in the [case study](docs/case-study.md).

## Approach

Measure the data before choosing rules, freeze scope and leakage controls
before building, prove a thin slice before the full batch, tune score
weights on validation only and evaluate the test period once, and report
from the same Gold tables the alerts come from. Balance columns never leave
Bronze, features use completed prior hours only, and every alert carries
the signals that fired.

## Problem

Fraud teams in payments companies need a trustworthy data pipeline that turns
raw transactions into a prioritized, explainable alert queue, with known data
quality, measured rule performance and a visible daily review workload. This
project builds that pipeline end to end on simulated data and measures it
honestly, including where it does not work.

## Architecture

```mermaid
flowchart LR
    A[PaySim zip] --> B[Python hourly replay]
    B --> C[Bronze raw_transactions<br/>append-only]
    C --> D[Silver stg_transactions<br/>deduplicated, no balances]
    D --> E[Gold dimensions and fact]
    E --> F[Destination history features<br/>prior hours only]
    F --> G[Three risk signals]
    G --> H[Unified scores and<br/>ranked alert selection]
    H --> I[Power BI kit and<br/>HTML dashboard]
    C --> J[Data quality results]
    J --> I
```

Design decisions that came from measuring the data first, not from templates:

- 99.85% of origin accounts appear once in PaySim, so sender-history and
  sender-velocity rules are invalid here. Destination history is the usable
  signal.
- Balance columns leak the label (`amount` equals the origin balance before
  the transaction in 97.82% of fraud rows), so all four balance columns stay
  in Bronze for documentation and never reach features, rules or any model.
- Fraud appears only in TRANSFER and CASH_OUT, so scoring is restricted to
  those types and large CASH_IN rows cannot consume the alert budget.
- Alert budget is an evaluation parameter, not alert identity. Scores live in
  `gold.fact_scores`, daily top-100 and top-500 selection in
  `gold.fact_alert_selection`, so rules, baselines and a future model compare
  at identical budgets.
- Features use completed prior hours only. Same-hour transactions never see
  each other, because order inside a simulation hour is unknown.

## Stack

Python, PostgreSQL 16, dbt, Docker Compose, Power BI (build kit), GitHub
Actions CI, Airflow DAG definition. No Spark, no Kubernetes, no deep
learning in v1, by design.

## Measured results

Three signals: high amount relative to the transaction type distribution in
the training period, first-seen destination, and night as a contextual
modifier that only adds score when another signal fires. Score weights were
tuned on validation days 21 to 25 only and frozen before the test period was
evaluated once. Training days are in-sample and labeled as such.

Test period, days 26 to 30, precision and recall at a fixed daily budget:

| Budget | Rules (3 signals) | Amount only | Random |
|---|---|---|---|
| Top 100/day | **70.80% / 26.66%** (354 of 1,328 fraud) | 65.60% / 24.70% | 4.00% / 1.51% |
| Top 500/day | **21.40% / 40.29%** (535 of 1,328 fraud) | 17.20% / 32.38% | 4.28% / 8.06% |

Honest reading: the rules beat amount-only at top 500 in every period and at
top 100 on test, but trail amount-only at top 100 on training and validation.
Amount alone also collapses to 0% precision on days 12 to 14, which is the
measured limit that motivated the extra signals. Full per-period tables are
in `output/step4-session-a-report.md` and the findings memo in
`docs/findings-memo.md`.

Pipeline proof on the full data: 720 hourly batches, 6,362,348 rows in
Bronze, Silver and Gold with exact reconciliation, 7,941 core fraud labels,
2,770,137 scored transactions, 3,000 alerts at top 100 per day. A full rerun
inserted 0 rows and produced an identical summary. Data quality tests pass
18 of 18, dbt build passes 43 of 43, and a late plus duplicate injection test
passes with cleanup restoring the exact original snapshot.

## Data

PaySim from Kaggle, dataset `ealaxi/paysim1`: 6,362,620 rows, 8,213 fraud
(0.129%). Download the zip and place it at `data/paysim1.zip`. It is excluded
from Git because of its size. Core evaluation scope is days 1 to 30; the
272-row all-fraud tail after day 30 is excluded and documented. Temporal
split: days 1 to 20 train, 21 to 25 validation, 26 to 30 test.

## How to run

```bash
pip install -r requirements.txt

# Thin slice, days 1 to 3, one command
python3 scripts/run_slice.py

# Full hourly batch, days 1 to 30
python3 scripts/run_batch.py --days 30

# Three signals, unified score, budgets and baselines
python3 scripts/step4_session_a.py
python3 scripts/test_signals.py

# Data quality tests and late/duplicate injection test
python3 scripts/dq_tests.py
python3 scripts/test_late_duplicate.py

# dbt models and tests
python3 scripts/run_dbt.py

# Power BI exports and dashboard data
python3 scripts/export_powerbi.py
```

Without `DATABASE_URL`, the scripts use an embedded local PostgreSQL, so the
slice runs with no server setup. For Docker Compose PostgreSQL:

```bash
docker compose up -d
DATABASE_URL=postgresql://fraud:fraud_local_only@localhost:54329/fraud \
  python3 scripts/run_batch.py --days 30
```

The credentials above are throwaway local development defaults, see
`.env.example`. Never reuse them outside your own machine.

CI runs the pipeline on a small synthetic fixture, reruns it to prove
idempotency, and runs the data quality tests. The Airflow DAG in
`airflow/dags/` schedules ingest, transform, score, select and quality checks;
it is syntax-checked, and has not yet run on a real Airflow server.

## Honest limits

- PaySim is simulated data. Nothing here is a production performance claim,
  and flagged fraud value is never presented as money saved, because fraud
  transactions in PaySim are cancelled inside the simulation.
- Distribution shift is severe: fraud prevalence rises from 0.089% in
  training to 0.576% in validation and 1.286% in test, so later precision
  looks better partly because fraud is more common. Results are reported per
  period and per day for that reason.
- The night signal is likely a simulator artifact: legitimate traffic
  collapses overnight while fraud continues. It is kept as a small modifier
  and flagged, not sold as fraud behavior.
- The amount signal may proxy simulation mechanics, since amount equals the
  pre-transaction origin balance in 97.82% of fraud rows. Excluding balances
  does not remove that pattern.
- Top 100 and top 500 alerts per day are experimental capacity assumptions,
  not a measured investigation capacity at any real company.
- The Power BI deliverable is a build kit in `powerbi/` (CSV exports, DAX
  measures, page-by-page build steps). The `.pbix` file itself is authored in
  Power BI Desktop, and the HTML dashboard in `output/dashboard.html` shows
  the same numbers from the same exports.

## Project structure

```text
scripts/    pipeline, slice, signals, tests, exports
sql/        PostgreSQL schema for Bronze, Silver and Gold
dbt/        dbt models and data tests
docs/       scope, data dictionary, architecture, backlog, findings memo
reports/    step 0 data check evidence
powerbi/    Power BI build kit: exports, DAX measures, build steps
airflow/    Airflow DAG definition
output/     run summaries, session report, HTML dashboard
```

## Roadmap

- Step 5, optional: Logistic Regression baseline and one LightGBM model,
  past-only features, compared with the rules at the same alert budgets.
- Step 6, optional: thin Microsoft Fabric showcase rebuilding one real path.
- Step 7, optional: streaming on a small synthetic event generator only,
  never mixed into fraud effectiveness measurement.

## License

MIT, see `LICENSE`.

# Case Study: Fraud Monitoring Pipeline

An hourly batch fraud monitoring system on PaySim transaction data, built as
a data engineering and analytics portfolio project for payments and fintech
roles. This page explains the problem, the approach, the measured outcome,
and the limits, in that order.

![Alert operations dashboard](images/dashboard.svg)

## Problem

Fraud teams in payments companies need a trustworthy data pipeline that turns
raw transactions into a prioritized, explainable alert queue, with known data
quality, measured rule performance, and a visible daily review workload. A
model score alone does not answer the operational questions: how many alerts
per day, how many are real, what does each rule contribute, and can the
pipeline be rerun without duplicating alerts?

The project answers those questions end to end on simulated data, and
measures the answer honestly, including where the approach does not work.

## Approach

The work was sequenced so that measurement came before building:

1. **Data check first.** PaySim was profiled before any rule was chosen:
   6,362,620 rows, 8,213 fraud (0.129%), fraud only in TRANSFER and CASH_OUT.
   Three findings shaped everything after: 99.85% of origin accounts appear
   once, so sender-history rules are invalid on this data; balance columns
   leak the label, since amount equals the origin balance before the
   transaction in 97.82% of fraud rows; and the 272-row all-fraud tail after
   day 30 would corrupt evaluation, so the core scope is days 1 to 30.
2. **Frozen scope and data dictionary.** Grains, keys, leakage controls,
   point-in-time feature rules, and alert identity were written down and
   reviewed before implementation. Alert budget is an evaluation parameter,
   not alert identity, so strategies compare at identical budgets.
3. **Thin slice, then full batch.** A three-day end-to-end slice proved the
   design, then the full 30 days ran as 720 hourly batches into append-only
   Bronze, deduplicated Silver with no balance columns, and Gold dimensions
   and facts in PostgreSQL, with dbt models and tests on top.
4. **Three explainable signals.** High amount relative to the transaction
   type distribution in the training period, first-seen destination, and
   night as a contextual modifier that only adds score when another signal
   fires. Features use completed prior hours only; same-hour transactions
   never see each other. Score weights were tuned on validation days 21 to
   25 only, frozen, and the test period was evaluated once.
5. **Reporting from the same tables.** A Power BI build kit (CSV exports,
   DAX measures, page-by-page build steps) and an HTML alert operations
   dashboard read the same Gold exports, so the numbers cannot drift apart.

Architecture:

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

Stack: Python, PostgreSQL 16, dbt, Docker Compose, Power BI build kit,
GitHub Actions CI, Airflow DAG definition. No Spark, no Kubernetes, and no
deep learning in v1, by design: the data volume and the hourly cadence do
not need them, and claiming otherwise would be decoration.

## Outcome

Test period, days 26 to 30, precision and recall at a fixed daily budget:

| Budget | Rules (3 signals) | Amount only | Random |
|---|---|---|---|
| Top 100/day | **70.80% / 26.66%** (354 of 1,328 fraud) | 65.60% / 24.70% | 4.00% / 1.51% |
| Top 500/day | **21.40% / 40.29%** (535 of 1,328 fraud) | 17.20% / 32.38% | 4.28% / 8.06% |

The honest reading matters as much as the headline: the rules beat
amount-only at top 500 in every period and at top 100 on test, but trail
amount-only at top 100 on training (39.65% vs 46.80%) and validation
(57.00% vs 59.20%). Amount alone also collapses to 0% precision on days 12
to 14, which is the measured limit that motivated the extra signals. Every
alert carries the signals that fired, so the queue is explainable to an
analyst, not just ranked.

## Engineering proof

- 720 hourly batches, 6,362,348 rows in Bronze, Silver, and Gold with exact
  count and amount reconciliation; 7,941 core fraud labels; 2,770,137
  scored transactions; 3,000 alerts at top 100 per day.
- A full rerun inserted 0 rows and produced an identical summary:
  idempotency is proven, not assumed.
- Data quality tests pass 18 of 18, including key uniqueness, relationships,
  batch lineage, and no balance columns beyond Bronze.
- dbt build passes 43 of 43 on the full data: 6 models and 37 data tests.
- A late plus duplicate injection test passes: redelivery changes nothing
  downstream, a late row recomputes from its step, no alert is duplicated,
  and cleanup restores the exact original snapshot.
- Signal tests pass 14 of 14, positive and negative per signal, including
  night alone must not fire.

## Honest limits

- PaySim is simulated data. Nothing here is a production performance claim,
  and flagged fraud value is never presented as money saved, because fraud
  transactions in PaySim are cancelled inside the simulation.
- Distribution shift is severe: fraud prevalence rises from 0.089% in
  training to 0.576% in validation and 1.286% in test, so later precision
  looks better partly because fraud is more common. Results are reported
  per period and per day for that reason.
- The night signal is likely a simulator artifact: legitimate traffic
  collapses overnight while fraud continues. It is kept as a small modifier
  and flagged, not sold as fraud behavior.
- The amount signal may proxy simulation mechanics. Excluding balances does
  not remove that pattern, and the case study does not pretend otherwise.
- Top 100 and top 500 alerts per day are experimental capacity assumptions,
  not a measured investigation capacity at any real company.
- The Power BI deliverable is a build kit; the `.pbix` file itself is
  authored in Power BI Desktop. CI runs on a synthetic fixture, and the
  Airflow DAG is syntax-checked but has not yet run on a real Airflow
  server.

## What I would do next

1. Add a model as a fourth scorer in the same contract: Logistic Regression
   baseline, then one LightGBM model, past-only features from the existing
   feature table, compared with the rules at the same budgets. The score and
   selection tables already support this without schema change.
2. Rebuild one real path in Microsoft Fabric (Lakehouse, pipeline, Power BI)
   as a thin showcase, rather than copying Gold tables.
3. Only then consider streaming, on a small synthetic event generator, with
   one velocity rule writing into the same alert tables. Streaming is an
   optional extension, never a completion condition.

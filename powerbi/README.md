# Power BI build kit

Honest status: there is no .pbix file in this repository, because a .pbix
cannot be authored outside Power BI Desktop. This folder is the build kit:
exported data, DAX measures, and the exact steps to build the report in
Power BI Desktop. The HTML dashboard at `output/dashboard.html` is built
from the same CSV files, so its numbers match this kit exactly.

Regenerate the data any time with:

```bash
python3 scripts/export_powerbi.py
```

## Data files (powerbi/data/)

| File | Grain | Columns |
|---|---|---|
| `agg_fraud_daily.csv` | simulation day x strategy x alert budget (180 rows) | simulation_day, scoring_strategy, strategy_version, alert_budget, transactions, fraud_labels, alerts, alert_precision, alert_recall, flagged_amount, fraud_amount_caught |
| `alert_queue_rules_v1.csv` | one selected rules_v1 alert, both budgets | simulation_day, alert_budget, rank_in_day, transaction_key, transaction_type, amount, hour_of_day, score, signal_amount, signal_first_seen, signal_night_modifier, is_fraud_label |
| `signal_validation.csv` | period x signal | period, signal, fired, coverage_pct, fraud_captured, capture_pct, precision_pct, lift |
| `daily_ceilings.csv` | simulation day | simulation_day, transactions, fraud_labels, eligible, max_recall_top100_pct, max_precision_top500_pct |

Notes: `is_fraud_label` is the PaySim evaluation label, shown for offline
measurement only. `fraud_amount_caught` is the sum of caught fraud amounts,
not money saved. Train days 1 to 20 are in-sample.

## Option A: import the CSV files (simplest)

1. Open Power BI Desktop, Get data, Text/CSV, and load the four files in
   `powerbi/data/` one by one. Keep the file names as table names:
   `agg_fraud_daily`, `alert_queue_rules_v1`, `signal_validation`,
   `daily_ceilings`.
2. In Power Query, set types: day, budget, rank, alerts, fraud_labels as
   whole numbers; precision, recall, amount, score as decimal numbers;
   signal flags and is_fraud_label as true/false.
3. Add a calculated column `period` on `agg_fraud_daily` and
   `alert_queue_rules_v1`:
   `period = IF([simulation_day] <= 20, "train (in-sample)", IF([simulation_day] <= 25, "validation", "test"))`

## Option B: connect PostgreSQL directly

1. Start the database: `docker compose up -d` from the project root, run
   `python3 scripts/run_batch.py` and `python3 scripts/step4_session_a.py`
   with `DATABASE_URL` set as in the main README.
2. In Power BI Desktop, Get data, PostgreSQL database, server
   `localhost:54329`, database `fraud`, import mode.
3. Load `gold.agg_fraud_daily` and build the alert queue with the query in
   `scripts/export_powerbi.py` (the `alert_queue_rules_v1.csv` dump) as a
   native query, so the report reads the same shape as the CSV kit.

## Relationships

The kit is deliberately flat. The only relationship worth adding:
`daily_ceilings[simulation_day]` one-to-many `agg_fraud_daily[simulation_day]`,
single direction from ceilings to daily. Do not relate the alert queue to
the daily aggregate; filter the queue by its own day and budget columns.

## Measures

Paste the measures from `powerbi/measures.dax` into the model (Modeling,
New measure, one at a time). They are written against the CSV table names
above and reproduce the session A numbers: test period, rules_v1, top 100
gives precision 70.80% and recall 26.66%; top 500 gives 21.40% and 40.29%.

## Report pages

1. **Alert operations overview.** Cards: Alerts, Fraud Caught, Precision,
   Recall, Flagged Amount (slicers: period = test, strategy = rules_v1,
   budget = 100). Line chart: precision and recall by simulation_day from
   `agg_fraud_daily`. Bar chart: alerts by day.
2. **Daily precision and recall by budget and strategy.** Matrix:
   period and budget rows, scoring_strategy columns, Precision and Recall
   measures. This page carries the honest comparison: rules win at top 500
   in every period and at top 100 on test, and trail amount_only at top 100
   on train and validation.
3. **Signal contribution.** Table from `signal_validation`: signal, fired,
   coverage, capture, precision, lift, sliced by period. Add the note that
   the night modifier is a likely simulator artifact.
4. **Alert queue.** Table from `alert_queue_rules_v1`: day, rank, type,
   amount, score, the three signal flags, label. Slicers: budget and day.
   Sort by day then rank. This is the analyst work queue view; labels are
   evaluation-only and would not exist in production.

## Publishing checklist

- Title the report with the simulation caveat: hourly batch monitoring on
  PaySim, not real-time prevention.
- Keep the train in-sample label visible wherever train numbers appear.
- Never label fraud amount caught as money saved.

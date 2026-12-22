#!/usr/bin/env python3
"""Data quality tests mirroring the mandatory list in docs/data-dictionary.md.

Each check returns a failed-row count; zero passes. Results are written to
gold.dq_results. Exit code is nonzero if any check fails. These checks also
run in CI on a small fixture, and the dbt project carries the equivalent
schema tests.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fraud_pipeline as fp

CHECKS = [
    ("silver_transaction_key_unique", "silver.stg_transactions",
     """select count(*) from (select transaction_key from silver.stg_transactions
        group by 1 having count(*) > 1) d"""),
    ("silver_not_null_keys_time_type_amount_accounts", "silver.stg_transactions",
     """select count(*) from silver.stg_transactions
        where transaction_key is null or event_time is null
           or transaction_type is null or amount is null
           or origin_account_id is null or destination_account_id is null"""),
    ("silver_amount_non_negative", "silver.stg_transactions",
     "select count(*) from silver.stg_transactions where amount < 0"),
    ("bronze_step_range", "bronze.raw_transactions",
     "select count(*) from bronze.raw_transactions where step < 1 or step > 743"),
    ("silver_core_scope_days", "silver.stg_transactions",
     """select count(*) from silver.stg_transactions
        where is_in_core_scope and (day < 1 or day > 30)"""),
    ("transaction_types_accepted", "silver.stg_transactions",
     """select count(*) from silver.stg_transactions
        where transaction_type not in
          ('CASH_IN','CASH_OUT','DEBIT','PAYMENT','TRANSFER')"""),
    ("fact_dim_time_relationship", "gold.fact_transactions",
     """select count(*) from gold.fact_transactions f
        left join gold.dim_time d using (date_key) where d.date_key is null"""),
    ("fact_dim_account_relationship", "gold.fact_transactions",
     """select count(*) from gold.fact_transactions f
        left join gold.dim_account o on o.account_key = f.origin_account_key
        left join gold.dim_account d on d.account_key = f.destination_account_key
        where o.account_key is null or d.account_key is null"""),
    ("fact_dim_type_relationship", "gold.fact_transactions",
     """select count(*) from gold.fact_transactions f
        left join gold.dim_transaction_type t using (transaction_type_key)
        where t.transaction_type_key is null"""),
    ("source_to_bronze_reconciliation", "bronze.raw_transactions",
     """select abs(
          (select coalesce(sum(rows_received),0) from bronze.pipeline_batches
            where batch_id like 'paysim-step-%')
          - (select count(*) from bronze.raw_transactions
              where batch_id like 'paysim-step-%'))"""),
    ("bronze_silver_gold_counts_explained", "silver.stg_transactions",
     """select abs((select count(*) from silver.stg_transactions)
                 - (select count(*) from gold.fact_transactions))
           + abs((select count(*) from silver.stg_transactions)
                 - (select count(*) from (
                      select distinct source_file_sha256, source_row_number
                      from bronze.raw_transactions) d))"""),
    ("amount_totals_reconcile", "gold.fact_transactions",
     """select case when abs(
               (select coalesce(sum(amount),0) from silver.stg_transactions)
             - (select coalesce(sum(amount),0) from gold.fact_transactions)) > 0.01
            then 1 else 0 end"""),
    ("no_balance_columns_beyond_bronze", "information_schema.columns",
     """select count(*) from information_schema.columns
        where table_schema in ('silver','gold')
          and (column_name like '%balance%' or column_name like 'is_flagged%')"""),
    ("labels_valid", "bronze.raw_transactions",
     "select count(*) from bronze.raw_transactions where is_fraud not in (0,1)"),
    ("batch_lineage_valid", "bronze.raw_transactions",
     """select count(*) from bronze.raw_transactions b
        left join bronze.pipeline_batches p using (batch_id)
        where p.batch_id is null"""),
    ("scores_eligible_types_only", "gold.fact_scores",
     """select count(*) from gold.fact_scores fs
        join silver.stg_transactions s using (transaction_key)
        where s.transaction_type not in ('TRANSFER','CASH_OUT')
           or not s.is_in_core_scope"""),
    ("alert_budget_per_day", "gold.fact_alert_selection",
     """select count(*) from (
          select simulation_day from gold.fact_alert_selection
          group by 1 having count(*) > 100 or max(rank_in_day) > 100
             or count(distinct rank_in_day) <> count(*)) d"""),
    ("agg_matches_selection", "gold.agg_fraud_daily",
     """select count(*) from gold.agg_fraud_daily a
        where a.alerts <> (select count(*) from gold.fact_alert_selection s
                            where s.simulation_day = a.simulation_day)"""),
]


def main():
    conn = fp.connect()
    cur = conn.cursor()
    fp.ensure_schema(cur)
    run_id = f"dq-{int(time.time())}"
    failures = 0
    for name, table, query in CHECKS:
        cur.execute(query)
        failed = int(cur.fetchone()[0])
        status = "pass" if failed == 0 else "fail"
        failures += failed != 0
        print(f"{status.upper():4} {name}: failed_rows={failed}")
        cur.execute(
            """insert into gold.dq_results
               (run_id, test_name, table_name, status, failed_rows)
               values (%s,%s,%s,%s,%s)
               on conflict (run_id, test_name) do update
                 set status = excluded.status,
                     failed_rows = excluded.failed_rows,
                     checked_at = now()""",
            (run_id, name, table, status, failed),
        )
    conn.commit()
    print(f"DQ run {run_id}: {len(CHECKS) - failures}/{len(CHECKS)} passed")
    conn.close()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()

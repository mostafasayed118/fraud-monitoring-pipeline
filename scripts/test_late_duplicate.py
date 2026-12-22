#!/usr/bin/env python3
"""Late and duplicate injection test (step 3 gate).

Against the loaded database, in isolated test batches that are removed at
the end:
  1. Duplicate redelivery: copy one small hourly batch into a new batch.
     Bronze grows, Silver/Gold/scores/alerts must not change.
  2. Late row: one new high-amount TRANSFER arriving late for an existing
     day. Silver/Gold/scores grow by one, the day still selects exactly
     the alert budget, no alert key is duplicated, and the late row enters
     the selection.
  3. Cleanup: delete both test batches, rebuild, counts return to the
     original snapshot.

Rebuilds use the same transform/score/select phases as the batch. A full
rebuild is a superset of recomputing from the late row step onward.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fraud_pipeline as fp

DUP_BATCH = "test-redelivery"
LATE_BATCH = "test-late-arrival"
LATE_HASH = "test-late-source-hash"


def snapshot(cur):
    cur.execute(
        """select (select count(*) from bronze.raw_transactions),
                  (select count(*) from silver.stg_transactions),
                  (select count(*) from gold.fact_transactions),
                  (select count(*) from gold.fact_scores),
                  (select count(*) from gold.fact_alert_selection),
                  (select coalesce(sum(alerts),0) from gold.agg_fraud_daily)""")
    keys = ["bronze", "silver", "gold_fact", "scores", "alerts", "agg_alerts"]
    return dict(zip(keys, cur.fetchone()))


def rebuild(cur, days):
    fp.transform(cur)
    fp.score(cur)
    fp.select(cur, days)


def check(label, condition, detail=""):
    print(f"{'PASS' if condition else 'FAIL'} {label} {detail}")
    if not condition:
        raise SystemExit(f"late/duplicate test failed: {label} {detail}")


def main():
    days = 30
    conn = fp.connect()
    cur = conn.cursor()
    fp.ensure_schema(cur)
    conn.commit()
    before = snapshot(cur)
    print("snapshot before:", before)
    check("database loaded", before["silver"] > 0, str(before))

    # Pick a small existing hourly batch to redeliver.
    cur.execute(
        """select batch_id, step, count(*) from bronze.raw_transactions
           where batch_id like 'paysim-step-%'
           group by batch_id, step order by count(*) asc limit 1""")
    src_batch, src_step, src_rows = cur.fetchone()
    print(f"redelivering {src_batch} step {src_step} rows {src_rows}")

    cur.execute("delete from bronze.raw_transactions where batch_id in (%s,%s)",
                (DUP_BATCH, LATE_BATCH))
    cur.execute("delete from bronze.pipeline_batches where batch_id in (%s,%s)",
                (DUP_BATCH, LATE_BATCH))
    for batch_id, step in ((DUP_BATCH, src_step), (LATE_BATCH, 700)):
        cur.execute(
            """insert into bronze.pipeline_batches
               (batch_id, source_system, source_file_sha256, step, status,
                rows_received, rows_inserted, amount_total, completed_at)
               values (%s,'paysim-test',%s,%s,'loaded',0,0,0,now())""",
            (batch_id, LATE_HASH, step),
        )
    cur.execute(
        """insert into bronze.raw_transactions
           select 'test-dup-' || source_row_number, %s, 2, source_system,
                  source_file_sha256, source_row_number, now(), step, type,
                  amount, name_orig, oldbalance_org, newbalance_orig, name_dest,
                  oldbalance_dest, newbalance_dest, is_fraud, is_flagged_fraud
           from bronze.raw_transactions where batch_id = %s""",
        (DUP_BATCH, src_batch),
    )
    conn.commit()
    rebuild(cur, days)
    conn.commit()
    after_dup = snapshot(cur)
    print("after duplicate:", after_dup)
    check("duplicate grows Bronze only",
          after_dup["bronze"] == before["bronze"] + src_rows
          and all(after_dup[k] == before[k]
                  for k in ("silver", "gold_fact", "scores", "alerts", "agg_alerts")),
          str(after_dup))

    # Late row: step 700 is day 30. Amount far above the TRANSFER p99, so it
    # must enter day 30 selection and displace the previous rank 100.
    cur.execute(
        """insert into bronze.raw_transactions
           (ingest_id, batch_id, delivery_seq, source_system, source_file_sha256,
            source_row_number, step, type, amount, name_orig, oldbalance_org,
            newbalance_orig, name_dest, oldbalance_dest, newbalance_dest,
            is_fraud, is_flagged_fraud)
           values ('test-late-1', %s, 1, 'paysim-test', %s, 1, 700, 'TRANSFER',
                   50000000, 'C999999999', 50000000, 0, 'C888888888', 0,
                   50000000, 1, 0)""",
        (LATE_BATCH, LATE_HASH),
    )
    conn.commit()
    rebuild(cur, days)
    conn.commit()
    after_late = snapshot(cur)
    print("after late row:", after_late)
    check("late row adds one Silver/Gold/score row",
          after_late["silver"] == before["silver"] + 1
          and after_late["gold_fact"] == before["gold_fact"] + 1
          and after_late["scores"] == before["scores"] + 1,
          str(after_late))
    check("alert total unchanged at budget",
          after_late["alerts"] == before["alerts"]
          and after_late["agg_alerts"] == before["agg_alerts"],
          str(after_late))
    cur.execute(
        """select count(*) from gold.fact_alert_selection sel
           join silver.stg_transactions s using (transaction_key)
           where s.origin_account_id = 'C999999999' and sel.simulation_day = 30""")
    check("late row selected in its day", cur.fetchone()[0] == 1)
    cur.execute(
        """select count(*) from (
             select transaction_key, scoring_strategy, alert_budget
             from gold.fact_alert_selection group by 1,2,3
             having count(*) > 1) d""")
    check("no duplicated alert keys", cur.fetchone()[0] == 0)

    cur.execute("delete from bronze.raw_transactions where batch_id in (%s,%s)",
                (DUP_BATCH, LATE_BATCH))
    cur.execute("delete from bronze.pipeline_batches where batch_id in (%s,%s)",
                (DUP_BATCH, LATE_BATCH))
    conn.commit()
    rebuild(cur, days)
    conn.commit()
    restored = snapshot(cur)
    print("after cleanup:", restored)
    check("cleanup restores snapshot", restored == before,
          f"{restored} vs {before}")
    print("Late and duplicate test: all checks passed")
    conn.close()


if __name__ == "__main__":
    main()

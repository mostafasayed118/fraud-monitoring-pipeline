#!/usr/bin/env python3
"""Fraud Monitoring hourly batch pipeline (step 3).

Phases, each idempotent and runnable independently:
  ingest     PaySim zip -> bronze.raw_transactions, one batch per simulation
             hour, append-only. A batch already in bronze.pipeline_batches
             is skipped, so rerunning ingestion inserts nothing.
  transform  Bronze -> silver.stg_transactions (deduplicated on
             transaction_key, balance columns never leave Bronze) and Gold
             dimensions plus fact_transactions, rebuilt deterministically.
  score      Amount signal only (step 4 adds the other signals), eligible
             types TRANSFER and CASH_OUT only, frozen training thresholds.
  select     Top 100 alerts per day into gold.fact_alert_selection,
             gold.agg_fraud_daily, summary JSON and dashboard page.

Uses DATABASE_URL if set (Docker Compose PostgreSQL), otherwise an embedded
local PostgreSQL via pgserver under .pgdata (override with FRAUD_PGDATA).
Data zip defaults to data/paysim1.zip (override with FRAUD_DATA_ZIP, used by
CI with a small synthetic fixture).
"""
import csv
import hashlib
import io
import json
import os
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIM_START = datetime(2027, 1, 1, tzinfo=timezone.utc)  # simulation start, UTC midnight
# Frozen from step 0: amount p99 by type on training days 1-20.
THRESHOLDS = {"TRANSFER": 10000000.0, "CASH_OUT": 578907.322}
THRESHOLD_VERSION = "v1-train-days-1-20"
SCORER, SCORER_VERSION = "amount_only", "v1"
ALERT_BUDGET = 100


def connect():
    url = os.environ.get("DATABASE_URL")
    if url:
        import psycopg
        conn = psycopg.connect(url)
    else:
        import pgserver
        import psycopg
        pgdata = os.environ.get("FRAUD_PGDATA", str(ROOT / ".pgdata"))
        server = pgserver.get_server(pgdata)
        conn = psycopg.connect(server.get_uri())
    cur = conn.cursor()
    # Local batch settings: bigger sort/hash memory, and no per-commit fsync
    # wait. A crash can lose the last committed batch, which ingestion then
    # replays because the batch row is lost with it. Documented tradeoff.
    cur.execute("set work_mem = '64MB'")
    cur.execute("set max_parallel_workers_per_gather = 0")
    cur.execute("set maintenance_work_mem = '256MB'")
    cur.execute("set synchronous_commit = off")
    # Batch analytics: hash joins over nested-loop index probes on millions
    # of rows, especially right after a truncate/rebuild with no stats yet.
    cur.execute("set enable_nestloop = off")
    conn.commit()
    return conn


def ensure_schema(cur):
    cur.execute((ROOT / "sql" / "schema.sql").read_text())


def data_zip():
    return Path(os.environ.get("FRAUD_DATA_ZIP", ROOT / "data" / "paysim1.zip"))


def source_hash(zpath):
    """SHA-256 of the extracted CSV, cached next to the zip by size+mtime."""
    cache = zpath.with_suffix(".sha256.json")
    stat = zpath.stat()
    if cache.exists():
        try:
            saved = json.loads(cache.read_text())
            if saved["size"] == stat.st_size and saved["mtime"] == int(stat.st_mtime):
                return saved["sha256"]
        except (ValueError, KeyError):
            pass
    with zipfile.ZipFile(zpath) as z:
        digest = hashlib.sha256()
        with z.open(z.namelist()[0]) as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
    file_hash = digest.hexdigest()
    try:
        cache.write_text(json.dumps(
            {"size": stat.st_size, "mtime": int(stat.st_mtime), "sha256": file_hash}))
    except OSError:
        pass
    return file_hash


def ingest(conn, cur, days):
    """Stream the CSV once, one hourly batch at a time. Already-loaded
    batches are skipped without COPY. PaySim rows are sorted by step; the
    reader stops at the first step beyond the requested days and asserts
    monotonic steps up to that point."""
    zpath = data_zip()
    if not zpath.exists():
        sys.exit(f"{zpath} missing: download Kaggle dataset ealaxi/paysim1 first")
    file_hash = source_hash(zpath)
    max_step = days * 24
    cur.execute("select batch_id from bronze.pipeline_batches")
    loaded = {r[0] for r in cur.fetchall()}

    stats = {"batches_seen": 0, "batches_loaded": 0, "batches_skipped": 0,
             "rows_received": 0, "rows_inserted": 0}

    def flush(step, rows):
        if step is None:
            return
        batch_id = f"paysim-step-{step:04d}"
        stats["batches_seen"] += 1
        stats["rows_received"] += len(rows)
        if batch_id in loaded:
            stats["batches_skipped"] += 1
            return
        cur.execute(
            """insert into bronze.pipeline_batches
               (batch_id, source_system, source_file_sha256, step, status,
                rows_received, rows_inserted, amount_total, completed_at)
               values (%s,'paysim',%s,%s,'loaded',%s,%s,%s,now())
               on conflict (batch_id) do nothing""",
            (batch_id, file_hash, step, len(rows), len(rows),
             sum(float(r["amount"]) for _, r in rows)),
        )
        if cur.rowcount == 0:  # another run loaded it first
            stats["batches_skipped"] += 1
            return
        # Batch is new, so (batch_id, source_row_number, delivery_seq) cannot
        # conflict: COPY straight into Bronze, no staging table.
        with cur.copy(
                "copy bronze.raw_transactions (ingest_id, batch_id, delivery_seq,"
                " source_system, source_file_sha256, source_row_number, step, type,"
                " amount, name_orig, oldbalance_org, newbalance_orig, name_dest,"
                " oldbalance_dest, newbalance_dest, is_fraud, is_flagged_fraud)"
                " from stdin") as cp:
            for row_number, r in rows:
                cp.write_row((f"{batch_id}-{row_number}", batch_id, 1, "paysim",
                              file_hash, row_number, step, r["type"], r["amount"],
                              r["nameOrig"], r["oldbalanceOrg"], r["newbalanceOrig"],
                              r["nameDest"], r["oldbalanceDest"], r["newbalanceDest"],
                              r["isFraud"], r["isFlaggedFraud"]))
        stats["batches_loaded"] += 1
        stats["rows_inserted"] += len(rows)
        conn.commit()  # batch lineage durable per hour, replay skips it

    with zipfile.ZipFile(zpath) as z:
        with z.open(z.namelist()[0]) as f:
            reader = csv.DictReader(io.TextIOWrapper(f))
            current_step, buffer, last_step = None, [], 0
            for row_number, r in enumerate(reader, start=1):
                step = int(r["step"])
                if step < last_step:
                    sys.exit(f"source not sorted by step at row {row_number}")
                last_step = step
                if step > max_step:
                    break
                if current_step is None:
                    current_step = step
                if step != current_step:
                    flush(current_step, buffer)
                    current_step, buffer = step, []
                buffer.append((row_number, r))
            flush(current_step, buffer)
    return stats


def transform(cur):
    """Rebuild Silver and Gold from Bronze. Rebuilding everything is a
    superset of the dictionary rule for late data (recompute from the late
    row step onward): results are identical, alerts are never duplicated
    because selection is rebuilt from scores with a primary key."""
    cur.execute("truncate silver.stg_transactions")
    # Deduplicate on transaction_key: a redelivered source record produces
    # the same key and is skipped. Bronze heap order is delivery order, so
    # the first delivery wins; duplicate content is identical by definition.
    cur.execute(
        """insert into silver.stg_transactions
           select encode(sha256(convert_to(
                      'paysim|' || source_file_sha256 || '|' || source_row_number,
                      'UTF8')), 'hex'),
                  batch_id,
                  source_file_sha256 || ':' || source_row_number,
                  %s::timestamptz + (step - 1) * interval '1 hour',
                  now(), step, (step - 1) / 24 + 1, mod(step - 1, 24),
                  type, amount, name_orig, name_dest, is_fraud = 1,
                  (step - 1) / 24 + 1 between 1 and 30
           from bronze.raw_transactions
           order by 1
           on conflict (transaction_key) do nothing""",
        (SIM_START.isoformat(),),
    )
    for table in ("gold.fact_alert_selection", "gold.fact_scores",
                  "gold.agg_fraud_daily", "gold.fact_transactions",
                  "gold.dim_account", "gold.dim_time", "gold.dim_transaction_type"):
        cur.execute(f"truncate {table} cascade")
    cur.execute(
        """insert into gold.dim_account
           select encode(sha256(convert_to(account_id, 'UTF8')), 'hex'),
                  account_id, left(account_id, 1), min(step), max(step)
           from (select origin_account_id as account_id, step
                   from silver.stg_transactions
                 union all
                 select destination_account_id, step
                   from silver.stg_transactions) a
           group by account_id
           order by 1"""
    )
    cur.execute(
        """insert into gold.dim_time
           select 'step-' || step, min(event_time), step, min(day),
                  min(hour_of_day), min(hour_of_day) between 0 and 7
           from silver.stg_transactions group by step"""
    )
    cur.execute(
        """insert into gold.dim_transaction_type
           select encode(sha256(convert_to(transaction_type, 'UTF8')), 'hex'),
                  transaction_type
           from (select distinct transaction_type from silver.stg_transactions) t"""
    )
    # Account and type keys are deterministic hashes, computed directly
    # instead of joining dimensions per row. Relationship integrity is
    # proven by DQ and dbt relationship tests, not per-row FK probes.
    cur.execute(
        """insert into gold.fact_transactions
           select s.transaction_key, 'step-' || s.step,
                  encode(sha256(convert_to(s.origin_account_id, 'UTF8')), 'hex'),
                  encode(sha256(convert_to(s.destination_account_id, 'UTF8')), 'hex'),
                  encode(sha256(convert_to(s.transaction_type, 'UTF8')), 'hex'),
                  s.amount, s.is_fraud_label, s.is_in_core_scope
           from silver.stg_transactions s
           order by s.transaction_key"""
    )


def score(cur):
    for typ, p99 in THRESHOLDS.items():
        cur.execute(
            """insert into gold.ref_amount_thresholds values (%s,%s,%s,'days 1-20')
               on conflict (threshold_version, transaction_type)
               do update set p99_amount = excluded.p99_amount""",
            (THRESHOLD_VERSION, typ, p99),
        )
    cur.execute("truncate gold.fact_scores")
    cur.execute(
        """insert into gold.fact_scores
           select s.transaction_key, %s, %s,
                  least(100, 100 * s.amount / t.p99_amount),
                  s.amount >= t.p99_amount, now()
           from silver.stg_transactions s
           join gold.ref_amount_thresholds t
             on t.transaction_type = s.transaction_type
            and t.threshold_version = %s
           where s.transaction_type in ('TRANSFER','CASH_OUT')
             and s.is_in_core_scope
           order by s.transaction_key""",
        (SCORER, SCORER_VERSION, THRESHOLD_VERSION),
    )


def select(cur, days):
    cur.execute("truncate gold.fact_alert_selection")
    cur.execute("truncate gold.agg_fraud_daily")
    cur.execute(
        """insert into gold.fact_alert_selection
           select %s, transaction_key, %s, %s, %s, rank_in_day, day, true
           from (
             select fs.transaction_key, s.day,
                    row_number() over (
                      partition by s.day
                      order by fs.score desc, s.amount desc,
                               fs.transaction_key asc) as rank_in_day
             from gold.fact_scores fs
             join silver.stg_transactions s using (transaction_key)
           ) ranked
           where rank_in_day <= %s""",
        (f"batch-days-1-{days}", SCORER, SCORER_VERSION,
         ALERT_BUDGET, ALERT_BUDGET),
    )
    cur.execute(
        """insert into gold.agg_fraud_daily
           select s.day, %s, %s, count(*),
                  count(*) filter (where s.is_fraud_label),
                  count(sel.transaction_key),
                  case when count(sel.transaction_key) > 0
                       then count(*) filter (
                              where sel.transaction_key is not null
                                and s.is_fraud_label)::numeric
                            / count(sel.transaction_key) end,
                  case when count(*) filter (where s.is_fraud_label) > 0
                       then count(*) filter (
                              where sel.transaction_key is not null
                                and s.is_fraud_label)::numeric
                            / count(*) filter (where s.is_fraud_label) end,
                  coalesce(sum(s.amount) filter (
                             where sel.transaction_key is not null), 0),
                  coalesce(sum(s.amount) filter (
                             where sel.transaction_key is not null
                               and s.is_fraud_label), 0)
           from silver.stg_transactions s
           left join gold.fact_alert_selection sel using (transaction_key)
           where s.is_in_core_scope
           group by s.day""",
        (SCORER, ALERT_BUDGET),
    )


def summary(cur, days):
    out = {"days": days}
    for label, query in [
        ("bronze_rows", "select count(*) from bronze.raw_transactions"),
        ("batches", "select count(*) from bronze.pipeline_batches"),
        ("silver_rows", "select count(*) from silver.stg_transactions"),
        ("gold_fact_rows", "select count(*) from gold.fact_transactions"),
        ("accounts", "select count(*) from gold.dim_account"),
        ("scored", "select count(*) from gold.fact_scores"),
        ("signal_amount_fired",
         "select count(*) from gold.fact_scores where signal_amount"),
        ("alerts_selected", "select count(*) from gold.fact_alert_selection"),
        ("fraud_labels",
         "select count(*) from silver.stg_transactions where is_fraud_label"),
    ]:
        cur.execute(query)
        out[label] = cur.fetchone()[0]
    cur.execute(
        """select simulation_day, transactions, fraud_labels, alerts,
                  alert_precision, alert_recall
           from gold.agg_fraud_daily order by simulation_day""")
    out["daily"] = [
        {"day": d, "transactions": t, "fraud": f, "alerts": a,
         "precision": float(p) if p is not None else None,
         "recall": float(r) if r is not None else None}
        for d, t, f, a, p, r in cur.fetchall()
    ]
    return out


def write_outputs(cur, days, summ):
    out_dir = Path(os.environ.get("FRAUD_OUTPUT_DIR", ROOT / "output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "batch-summary.json").write_text(json.dumps(summ, indent=2))
    cur.execute(
        """select s.day, s.transaction_type, s.amount, fs.score, s.is_fraud_label
           from gold.fact_alert_selection sel
           join silver.stg_transactions s using (transaction_key)
           join gold.fact_scores fs using (transaction_key)
           order by s.day, sel.rank_in_day limit 10""")
    top = cur.fetchall()
    rows_html = "".join(
        f"<tr><td>{d['day']}</td><td>{d['transactions']:,}</td><td>{d['fraud']}</td>"
        f"<td>{d['alerts']}</td><td>{(d['precision'] or 0) * 100:.2f}%</td>"
        f"<td>{(d['recall'] or 0) * 100:.2f}%</td></tr>" for d in summ["daily"])
    top_html = "".join(
        f"<tr><td>{d}</td><td>{t}</td><td>{float(a):,.0f}</td>"
        f"<td>{float(sc):.1f}</td><td>{'fraud' if f else ''}</td></tr>"
        for d, t, a, sc, f in top)
    (out_dir / "dashboard.html").write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Fraud Monitoring batch dashboard</title>
<style>body{{font-family:system-ui;margin:2rem;color:#14202e}}table{{border-collapse:collapse;margin:1rem 0}}
td,th{{border:1px solid #ccd;padding:.4rem .8rem;text-align:right}}th{{background:#eef2f7}}</style></head>
<body><h1>Fraud Monitoring, hourly batch days 1 to {days}</h1>
<p>PaySim hourly replay, amount signal only, top {ALERT_BUDGET} alerts per day.
Days 1 to 20 are training days, so their results are in-sample. Later days have
far less legitimate volume and higher fraud prevalence, which lifts precision
without the signal getting better. Not a production estimate.</p>
<p>Bronze {summ['bronze_rows']:,} rows in {summ['batches']} batches. Silver {summ['silver_rows']:,}.
Gold fact {summ['gold_fact_rows']:,}. Scored {summ['scored']:,}. Alerts {summ['alerts_selected']:,}.</p>
<h2>Daily</h2><table><tr><th>Day</th><th>Transactions</th><th>Fraud</th><th>Alerts</th><th>Precision</th><th>Recall</th></tr>{rows_html}</table>
<h2>Top alerts</h2><table><tr><th>Day</th><th>Type</th><th>Amount</th><th>Score</th><th>Label</th></tr>{top_html}</table>
</body></html>""")
    return out_dir


def run_phase(conn, cur, phase, days):
    started = time.time()
    result = {}
    if phase in ("ingest", "all"):
        result["ingest"] = ingest(conn, cur, days)
    conn.commit()
    if phase in ("transform", "all"):
        transform(cur)
        conn.commit()
    if phase in ("score", "all"):
        score(cur)
        conn.commit()
    if phase in ("select", "all"):
        select(cur, days)
        conn.commit()
    result["seconds"] = round(time.time() - started, 1)
    return result

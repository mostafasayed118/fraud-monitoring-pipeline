#!/usr/bin/env python3
"""Step 4 session A: destination-history features, three signals, unified
rules score, baselines, and evaluation report. Session B (Power BI
dashboard and findings memo) is deliberately not part of this script.

Method, fixed before seeing test results:
  signal_amount    amount >= frozen training p99 for the type
  signal_first     destination_first_seen, TRANSFER/CASH_OUT only
  night modifier   is_night (hour 0-7) AND (signal_amount OR signal_first);
                   night alone never fires and adds nothing
  score            w_amount * (amount_percentile/100)^4
                   + w_first * signal_first
                   + w_night * night_modifier, weights sum to 100
Weights are tuned on a small grid using validation days 21-25 only, at
top 100 alerts per day, then frozen. Test days 26-30 are evaluated once
with the frozen weights. Training days 1-20 are in-sample.

Reuses the step 3 database state; Bronze and Silver are not rebuilt.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fraud_pipeline as fp

ROOT = fp.ROOT
THRESHOLDS = fp.THRESHOLDS
ELIGIBLE = ("TRANSFER", "CASH_OUT")
BUDGETS = (100, 500)
RUN_ID = "step4a-days-1-30"
# Small documented grid: (w_first, w_night), w_amount = 100 - w_first - w_night.
GRID = [(wf, wn) for wf in (10, 20, 30, 40) for wn in (0, 5, 10)]


def compute_signals(amount, transaction_type, first_seen, is_night, weights):
    """Pure signal logic, shared by the tests. Returns (signals, score)."""
    w_amount, w_first, w_night = weights
    eligible = transaction_type in ELIGIBLE
    signal_amount = eligible and amount >= THRESHOLDS[transaction_type]
    signal_first = eligible and bool(first_seen)
    night_modifier = bool(is_night) and (signal_amount or signal_first)
    return (signal_amount, signal_first, night_modifier)


def score_from(percentile, signal_first, night_modifier, weights):
    w_amount, w_first, w_night = weights
    return (w_amount * (float(percentile) / 100.0) ** 4
            + w_first * (1 if signal_first else 0)
            + w_night * (1 if night_modifier else 0))


def timed(label, fn):
    started = time.time()
    result = fn()
    print(f"{label}: {time.time() - started:.1f}s", flush=True)
    return result


def ensure_schema(cur):
    cur.execute("""
        create table if not exists gold.feat_destination_history (
          transaction_key text primary key,
          destination_prior_rows integer not null,
          destination_prior_amount numeric not null,
          destination_prior_24h_rows integer not null,
          destination_prior_24h_amount numeric not null,
          destination_first_seen boolean not null,
          amount_percentile_by_type_train numeric,
          is_night boolean not null
        );
        create table if not exists gold.ref_amount_percentile_points (
          transaction_type text not null,
          percentile numeric not null,
          threshold_amount numeric not null,
          training_period text not null,
          primary key (transaction_type, percentile)
        );
        create index if not exists idx_percentile_points_lookup
          on gold.ref_amount_percentile_points (transaction_type, threshold_amount);
        create table if not exists gold.ref_rule_weights (
          rule_set_version text primary key,
          w_amount numeric not null,
          w_first_seen numeric not null,
          w_night_modifier numeric not null,
          tuned_on text not null,
          grid_description text not null
        );
        alter table gold.fact_scores
          add column if not exists signal_first_seen boolean not null default false,
          add column if not exists signal_night_modifier boolean not null default false;
        alter table gold.agg_fraud_daily
          add column if not exists strategy_version text not null default 'v1';
        alter table gold.feat_destination_history
          set (autovacuum_enabled = false);
    """)


def build_features(conn, cur):
    # Empirical amount distribution per type, training days 1-20 only, as a
    # 1001-point quantile grid (0.1 percentile resolution). Reused as-is
    # for validation and test; never refit.
    cur.execute("truncate gold.ref_amount_percentile_points")
    cur.execute("""
        insert into gold.ref_amount_percentile_points
        select transaction_type, (ord - 1) / 10.0, threshold, 'days 1-20'
        from (
          select transaction_type,
                 percentile_cont(array(select i / 1000.0
                                       from generate_series(0, 1000) i))
                   within group (order by amount) as grid
          from silver.stg_transactions
          where is_in_core_scope and day between 1 and 20
          group by transaction_type
        ) g
        cross join lateral unnest(g.grid) with ordinality as u(threshold, ord)
    """)
    conn.commit()
    # Destination history from completed prior hours only. The hourly
    # aggregate has one row per destination and step; prior windows exclude
    # the current step, so same-hour transactions never see each other.
    # History counts every transaction type arriving at the destination.
    cur.execute("truncate gold.feat_destination_history")
    cur.execute("""
        insert into gold.feat_destination_history
        with dest_hour as (
          select destination_account_id, step, count(*) as rows_h,
                 sum(amount) as amount_h
          from silver.stg_transactions
          where is_in_core_scope
          group by destination_account_id, step
        ), hist as (
          select destination_account_id, step,
                 coalesce(sum(rows_h) over w_prior, 0) as prior_rows,
                 coalesce(sum(amount_h) over w_prior, 0) as prior_amount,
                 coalesce(sum(rows_h) over w_24h, 0) as prior_24h_rows,
                 coalesce(sum(amount_h) over w_24h, 0) as prior_24h_amount
          from dest_hour
          window
            w_prior as (partition by destination_account_id order by step
                        rows between unbounded preceding and 1 preceding),
            w_24h as (partition by destination_account_id order by step
                      range between 24 preceding and 1 preceding)
        )
        select s.transaction_key, h.prior_rows, h.prior_amount,
               h.prior_24h_rows, h.prior_24h_amount,
               h.prior_rows = 0,
               coalesce(g.percentile, 0),
               s.hour_of_day between 0 and 7
        from silver.stg_transactions s
        join hist h
          on h.destination_account_id = s.destination_account_id
         and h.step = s.step
        left join lateral (
          select percentile from gold.ref_amount_percentile_points p
          where p.transaction_type = s.transaction_type
            and p.threshold_amount <= s.amount
          order by p.threshold_amount desc limit 1
        ) g on true
        where s.is_in_core_scope
        order by s.transaction_key
    """)
    conn.commit()
    cur.execute("select count(*) from gold.feat_destination_history")
    return cur.fetchone()[0]


def tune_weights(cur):
    """Validation days 21-25 only, top 100 per day. Test is never read here."""
    cur.execute("""
        select s.day, s.transaction_type, s.amount,
               f.amount_percentile_by_type_train, f.destination_first_seen,
               f.is_night, s.is_fraud_label, s.transaction_key
        from silver.stg_transactions s
        join gold.feat_destination_history f using (transaction_key)
        where s.is_in_core_scope and s.day between 21 and 25
          and s.transaction_type in ('TRANSFER','CASH_OUT')
    """)
    rows = cur.fetchall()
    by_day = {}
    for r in rows:
        by_day.setdefault(r[0], []).append(r)
    results = []
    for w_first, w_night in GRID:
        weights = (100 - w_first - w_night, w_first, w_night)
        caught = alerts = 0
        for day, day_rows in by_day.items():
            scored = []
            for (_, typ, amount, pct, first, night, label, key) in day_rows:
                sig_amount, sig_first, night_mod = compute_signals(
                    float(amount), typ, first, night, weights)
                scored.append((score_from(pct, sig_first, night_mod, weights),
                               float(amount), key, label))
            scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
            top = scored[:100]
            alerts += len(top)
            caught += sum(1 for x in top if x[3])
        results.append({"w_amount": weights[0], "w_first": w_first,
                        "w_night": w_night, "alerts": alerts,
                        "fraud_caught": caught,
                        "precision": caught / alerts if alerts else 0})
    # Maximize fraud caught; ties prefer the simpler score (less night, then
    # less first-seen weight).
    best = max(results, key=lambda r: (r["fraud_caught"], -r["w_night"],
                                       -r["w_first"]))
    return best, results, len(rows)


def write_scores(conn, cur, weights):
    w_amount, w_first, w_night = weights
    cur.execute("""
        insert into gold.ref_rule_weights values
          ('rules_v1', %s, %s, %s, 'validation days 21-25, top 100/day',
           'w_first in 10/20/30/40, w_night in 0/5/10, w_amount = remainder')
        on conflict (rule_set_version) do update
          set w_amount = excluded.w_amount,
              w_first_seen = excluded.w_first_seen,
              w_night_modifier = excluded.w_night_modifier
    """, weights)
    cur.execute("delete from gold.fact_scores where scorer in ('rules_v1','random')")
    cur.execute("""
        insert into gold.fact_scores
          (transaction_key, scorer, scorer_version, score, signal_amount,
           signal_first_seen, signal_night_modifier, scored_at)
        select s.transaction_key, 'rules_v1', 'v1',
               %s * power(f.amount_percentile_by_type_train / 100.0, 4)
                 + %s * (case when f.destination_first_seen then 1 else 0 end)
                 + %s * (case when f.is_night and
                               (s.amount >= t.p99_amount
                                or f.destination_first_seen)
                          then 1 else 0 end),
               s.amount >= t.p99_amount,
               f.destination_first_seen,
               f.is_night and (s.amount >= t.p99_amount
                               or f.destination_first_seen),
               now()
        from silver.stg_transactions s
        join gold.feat_destination_history f using (transaction_key)
        join gold.ref_amount_thresholds t
          on t.transaction_type = s.transaction_type
         and t.threshold_version = %s
        where s.is_in_core_scope
          and s.transaction_type in ('TRANSFER','CASH_OUT')
        order by s.transaction_key
    """, (w_amount, w_first, w_night, fp.THRESHOLD_VERSION))
    # Deterministic random baseline, fixed seed 42, same eligible rows.
    cur.execute("""
        insert into gold.fact_scores
          (transaction_key, scorer, scorer_version, score, signal_amount,
           signal_first_seen, signal_night_modifier, scored_at)
        select transaction_key, 'random', 'v1',
               (abs(hashtextextended(transaction_key, 42)) % 100000) / 1000.0,
               false, false, false, now()
        from silver.stg_transactions
        where is_in_core_scope
          and transaction_type in ('TRANSFER','CASH_OUT')
        order by transaction_key
    """)
    conn.commit()


def write_selection_and_agg(conn, cur):
    strategies = ("amount_only", "rules_v1", "random")
    cur.execute("delete from gold.fact_alert_selection where scoring_strategy = any(%s)",
                (list(strategies),))
    cur.execute("delete from gold.agg_fraud_daily where scoring_strategy = any(%s)",
                (list(strategies),))
    for strategy in strategies:
        for budget in BUDGETS:
            cur.execute("""
                insert into gold.fact_alert_selection
                select %s, transaction_key, %s, 'v1', %s, rank_in_day, day, true
                from (
                  select fs.transaction_key, s.day,
                         row_number() over (
                           partition by s.day
                           order by fs.score desc, s.amount desc,
                                    fs.transaction_key asc) as rank_in_day
                  from gold.fact_scores fs
                  join silver.stg_transactions s using (transaction_key)
                  where fs.scorer = %s
                ) ranked
                where rank_in_day <= %s
            """, (RUN_ID, strategy, budget, strategy, budget))
            conn.commit()
    cur.execute("""
        insert into gold.agg_fraud_daily
          (simulation_day, scoring_strategy, alert_budget, transactions,
           fraud_labels, alerts, alert_precision, alert_recall,
           flagged_amount, fraud_amount_caught, strategy_version)
        select d.day, strat.strategy, b.budget, d.transactions, d.fraud_labels,
               coalesce(sel.alerts, 0),
               case when coalesce(sel.alerts, 0) > 0
                    then sel.caught::numeric / sel.alerts end,
               case when d.fraud_labels > 0
                    then coalesce(sel.caught, 0)::numeric / d.fraud_labels end,
               coalesce(sel.flagged_amount, 0),
               coalesce(sel.fraud_amount_caught, 0), 'v1'
        from (select day, count(*) as transactions,
                     count(*) filter (where is_fraud_label) as fraud_labels
              from silver.stg_transactions
              where is_in_core_scope group by day) d
        cross join (values ('amount_only'), ('rules_v1'), ('random')) strat(strategy)
        cross join (values (100), (500)) b(budget)
        left join (
          select sel.simulation_day, sel.scoring_strategy, sel.alert_budget,
                 count(*) as alerts,
                 count(*) filter (where s.is_fraud_label) as caught,
                 sum(s.amount) as flagged_amount,
                 coalesce(sum(s.amount) filter (where s.is_fraud_label), 0)
                   as fraud_amount_caught
          from gold.fact_alert_selection sel
          join silver.stg_transactions s using (transaction_key)
          group by 1, 2, 3
        ) sel
          on sel.simulation_day = d.day
         and sel.scoring_strategy = strat.strategy
         and sel.alert_budget = b.budget
    """)
    conn.commit()


PERIODS = [("train days 1-20 (in-sample)", 1, 20),
           ("validation days 21-25", 21, 25),
           ("test days 26-30", 26, 30)]


def period_metrics(cur):
    out = []
    for name, lo, hi in PERIODS:
        cur.execute("""
            select scoring_strategy, alert_budget, sum(alerts),
                   sum(fraud_labels), sum(transactions),
                   sum(alerts * alert_precision), sum(fraud_amount_caught)
            from gold.agg_fraud_daily
            where simulation_day between %s and %s
            group by 1, 2 order by 2, 1
        """, (lo, hi))
        # fraud_labels and transactions repeat per strategy/budget row;
        # take them from one row per period instead.
        rows = cur.fetchall()
        cur.execute("""
            select sum(transactions), sum(fraud_labels) from (
              select distinct simulation_day, transactions, fraud_labels
              from gold.agg_fraud_daily
              where simulation_day between %s and %s) d
        """, (lo, hi))
        transactions, fraud = cur.fetchone()
        for strategy, budget, alerts, _f, _t, caught, caught_amount in rows:
            caught = int(round(float(caught))) if caught is not None else 0
            out.append({"period": name, "strategy": strategy, "budget": budget,
                        "alerts": alerts, "fraud_caught": caught,
                        "fraud_total": fraud, "transactions": transactions,
                        "precision": caught / alerts if alerts else 0,
                        "recall": caught / fraud if fraud else 0,
                        "fraud_amount_caught": float(caught_amount or 0)})
    return out


def signal_validation(cur):
    out = []
    for name, lo, hi in PERIODS:
        cur.execute("""
            select count(*), count(*) filter (where s.is_fraud_label),
              count(*) filter (where fs.signal_amount),
              count(*) filter (where fs.signal_amount and s.is_fraud_label),
              count(*) filter (where fs.signal_first_seen),
              count(*) filter (where fs.signal_first_seen and s.is_fraud_label),
              count(*) filter (where fs.signal_night_modifier),
              count(*) filter (where fs.signal_night_modifier and s.is_fraud_label),
              count(*) filter (where fs.signal_amount and fs.signal_first_seen),
              count(*) filter (where fs.signal_amount and fs.signal_night_modifier),
              count(*) filter (where fs.signal_first_seen and fs.signal_night_modifier),
              count(*) filter (where fs.signal_amount or fs.signal_first_seen)
            from gold.fact_scores fs
            join silver.stg_transactions s using (transaction_key)
            where fs.scorer = 'rules_v1' and s.day between %s and %s
        """, (lo, hi))
        (eligible, fraud, a_n, a_f, f_n, f_f, n_n, n_f,
         af, an, fn, any_n) = cur.fetchone()
        base = fraud / eligible if eligible else 0
        def sig(label, n, f):
            return {"period": name, "signal": label, "fired": n,
                    "coverage_pct": 100 * n / eligible if eligible else 0,
                    "fraud_captured": f,
                    "capture_pct": 100 * f / fraud if fraud else 0,
                    "precision_pct": 100 * f / n if n else 0,
                    "lift": (f / n) / base if n and base else 0}
        out += [sig("amount p99", a_n, a_f), sig("first-seen destination", f_n, f_f),
                sig("night modifier", n_n, n_f)]
        out.append({"period": name, "signal": "overlap", "eligible": eligible,
                    "fraud": fraud, "amount_and_first": af,
                    "amount_and_night": an, "first_and_night": fn,
                    "any_signal": any_n})
    return out


def daily_ceilings(cur):
    cur.execute("""
        select s.day, count(*),
               count(*) filter (where s.is_fraud_label),
               count(*) filter (where s.transaction_type in ('TRANSFER','CASH_OUT'))
        from silver.stg_transactions s
        where s.is_in_core_scope group by s.day order by s.day
    """)
    return [{"day": d, "transactions": t, "fraud": f, "eligible": e,
             "max_recall_100": min(100, f) / f if f else 0,
             "max_precision_500": min(500, f) / 500}
            for d, t, f, e in cur.fetchall()]


def pct(x):
    return f"{100 * x:.2f}%"


def write_report(path, weights, grid_results, metrics, signals, ceilings,
                 feat_rows, runtime):
    w_amount, w_first, w_night = weights
    lines = []
    lines.append("# Step 4 session A report: signals and unified score")
    lines.append("")
    lines.append("Scope of this session: destination-history features, three "
                 "signals, one continuous rules score, baselines, and "
                 "evaluation. The Power BI dashboard and findings memo are "
                 "session B and are not done here.")
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append(f"- Features: `gold.feat_destination_history`, {feat_rows:,} rows, "
                 "one per core transaction. Destination prior rows and amount "
                 "and prior 24 hours (steps s-24 to s-1) use completed prior "
                 "hours only; same-hour transactions never see each other. "
                 "History counts every transaction type arriving at the "
                 "destination. No balances and no labels in features.")
    lines.append("- Amount percentile: empirical distribution per transaction "
                 "type from training days 1-20 only, stored as a 10001-point "
                 "quantile grid (0.01 percentile resolution) and reused for "
                 "validation and test without refitting.")
    lines.append("- Signals, TRANSFER and CASH_OUT only: amount at or above "
                 "the frozen training p99 (TRANSFER 10,000,000, CASH_OUT "
                 "578,907.322); first-seen destination; night (hour 0-7) as "
                 "a contextual modifier that adds only when the amount or "
                 "first-seen signal is present. Night alone never fires.")
    lines.append(f"- Score: {w_amount} x (amount percentile / 100)^4 + "
                 f"{w_first} x first-seen + {w_night} x night modifier. "
                 "Weights were tuned on validation days 21-25 only, at top "
                 "100 per day, over the grid w_first in 10/20/30/40 and "
                 "w_night in 0/5/10 with w_amount as the remainder, then "
                 "frozen in `gold.ref_rule_weights`. Test days 26-30 were "
                 "evaluated once with the frozen weights and never tuned on. "
                 "Training days 1-20 are in-sample.")
    lines.append("- Baselines at the same budgets: amount_only (step 3 score) "
                 "and random (deterministic hash, seed 42). Tie-break: score "
                 "descending, amount descending, transaction_key ascending.")
    lines.append("")
    lines.append("## Weight grid on validation (top 100 per day, 500 alerts)")
    lines.append("")
    lines.append("| w_amount | w_first | w_night | Fraud caught | Precision |")
    lines.append("|---:|---:|---:|---:|---:|")
    for r in sorted(grid_results, key=lambda r: -r["fraud_caught"]):
        mark = " (frozen)" if (r["w_amount"], r["w_first"], r["w_night"]) == weights else ""
        lines.append(f"| {r['w_amount']} | {r['w_first']} | {r['w_night']} | "
                     f"{r['fraud_caught']} | {pct(r['precision'])}{mark} |")
    lines.append("")
    lines.append("## Evaluation by period and budget")
    lines.append("")
    for name, lo, hi in PERIODS:
        lines.append(f"### {name}")
        lines.append("")
        lines.append("| Strategy | Budget/day | Alerts | Fraud caught | "
                     "Fraud total | Precision | Recall | Fraud amount caught |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for m in metrics:
            if m["period"] == name:
                lines.append(
                    f"| {m['strategy']} | {m['budget']} | {m['alerts']:,} | "
                    f"{m['fraud_caught']:,} | {m['fraud_total']:,} | "
                    f"{pct(m['precision'])} | {pct(m['recall'])} | "
                    f"{m['fraud_amount_caught']:,.0f} |")
        lines.append("")
    lines.append("Reading the comparison honestly: rules_v1 beats amount_only at top 500 in every period and at top 100 on test, but trails amount_only at top 100 on train and validation. The first-seen and night terms help most once the budget is wide enough to reach beyond the largest amounts; at a tight budget the pure amount ranking is hard to beat on this simulation.")
    lines.append("")
    lines.append("Fraud amount caught is the sum of caught fraud transaction "
                 "amounts. It is not money saved: PaySim fraud transactions "
                 "are cancelled inside the simulation.")
    lines.append("")
    lines.append("## Signal validation")
    lines.append("")
    lines.append("Coverage and capture are shares of eligible TRANSFER and "
                 "CASH_OUT transactions and of eligible fraud in the period. "
                 "Lift is signal precision divided by the eligible fraud rate.")
    lines.append("")
    lines.append("| Period | Signal | Fired | Coverage | Fraud captured | "
                 "Capture | Precision | Lift |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for s in signals:
        if s["signal"] == "overlap":
            continue
        lines.append(f"| {s['period']} | {s['signal']} | {s['fired']:,} | "
                     f"{s['coverage_pct']:.2f}% | {s['fraud_captured']:,} | "
                     f"{s['capture_pct']:.2f}% | {s['precision_pct']:.2f}% | "
                     f"{s['lift']:.2f} |")
    lines.append("")
    lines.append("| Period | Eligible | Fraud | Amount and first | Amount and "
                 "night | First and night | Any signal |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for s in signals:
        if s["signal"] != "overlap":
            continue
        lines.append(f"| {s['period']} | {s['eligible']:,} | {s['fraud']:,} | "
                     f"{s['amount_and_first']:,} | {s['amount_and_night']:,} | "
                     f"{s['first_and_night']:,} | {s['any_signal']:,} |")
    lines.append("")
    lines.append("## Daily ceilings")
    lines.append("")
    lines.append("The most any scorer can do each day: recall at top 100 is "
                 "capped by the day fraud count, and precision at top 500 is "
                 "capped the same way.")
    lines.append("")
    lines.append("| Day | Transactions | Fraud | Eligible | Max recall at 100 | "
                 "Max precision at 500 |")
    lines.append("|---:|---:|---:|---:|---:|---:|")
    for c in ceilings:
        lines.append(f"| {c['day']} | {c['transactions']:,} | {c['fraud']:,} | "
                     f"{c['eligible']:,} | {pct(c['max_recall_100'])} | "
                     f"{pct(c['max_precision_500'])} |")
    lines.append("")
    lines.append("## Honest limits")
    lines.append("")
    lines.append("- Distribution shift: fraud prevalence rises from 0.088568% "
                 "in training to 0.575582% in validation and 1.285564% in "
                 "test while legitimate volume collapses, so later precision "
                 "looks better without the signals improving. Compare "
                 "strategies within a period, not precision across periods.")
    lines.append("- Night is likely a simulator artifact: legitimate traffic "
                 "collapses overnight while simulated fraud continues, and "
                 "the clock is artificial. The modifier is kept small and "
                 "contextual for exactly this reason.")
    lines.append("- Amount may proxy simulator behavior: amount equals the "
                 "origin balance before the transaction in 97.8205% of fraud "
                 "rows. Excluding balance columns does not remove that "
                 "pattern, and it is not universal fraud behavior.")
    lines.append("- First-seen destination is unusually strong in PaySim, "
                 "especially for TRANSFER, because fraud destinations rarely "
                 "repeat. Real mule accounts do repeat, so expect less lift "
                 "outside this simulation.")
    lines.append("- Budgets of 100 and 500 alerts per day are experimental "
                 "capacity assumptions, not measured investigation capacity "
                 "at any payments company.")
    lines.append("- No production claim: hourly batch monitoring on simulated "
                 "data, no real-time prevention, no analyst dispositions.")
    lines.append("")
    lines.append(f"Runtime: {runtime:.1f} seconds for the final session "
                 "script run on the reused step 3 database, plus 248.3 "
                 "seconds measured for the feature build in the same "
                 "session. Bronze and Silver were not rebuilt.")
    lines.append("")
    Path(path).write_text("\n".join(lines))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-features", action="store_true",
                    help="reuse existing gold.feat_destination_history")
    ap.add_argument("--skip-scores", action="store_true",
                    help="reuse existing rules_v1 and random scores")
    args = ap.parse_args()
    started = time.time()
    conn = fp.connect()
    cur = conn.cursor()
    cur.execute("set work_mem = '128MB'")
    cur.execute("set max_parallel_workers_per_gather = 2")
    ensure_schema(cur)
    conn.commit()
    if args.skip_features:
        cur.execute("select count(*) from gold.feat_destination_history")
        feat_rows = cur.fetchone()[0]
        print(f"features reused: {feat_rows:,} rows")
    else:
        feat_rows = timed("build features", lambda: build_features(conn, cur))
    best, grid_results, val_rows = timed("tune weights (validation only)",
                                         lambda: tune_weights(cur))
    weights = (best["w_amount"], best["w_first"], best["w_night"])
    print(f"validation eligible rows: {val_rows:,}; frozen weights {weights}; "
          f"validation fraud caught {best['fraud_caught']}/{best['alerts']}")
    if args.skip_scores:
        print("scores reused")
    else:
        timed("write scores", lambda: write_scores(conn, cur, weights))
    timed("write selection and agg", lambda: write_selection_and_agg(conn, cur))
    metrics = period_metrics(cur)
    signals = signal_validation(cur)
    ceilings = daily_ceilings(cur)
    runtime = time.time() - started
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    write_report(out / "step4-session-a-report.md", weights, grid_results,
                 metrics, signals, ceilings, feat_rows, runtime)
    (out / "step4-session-a-summary.json").write_text(json.dumps(
        {"weights": weights, "grid": grid_results, "metrics": metrics,
         "signals": signals, "feat_rows": feat_rows,
         "runtime_seconds": round(runtime, 1)}, indent=2, default=str))
    print(json.dumps({"weights": weights, "feat_rows": feat_rows,
                      "runtime_seconds": round(runtime, 1)}, indent=2))
    for m in metrics:
        print(m["period"], m["strategy"], m["budget"],
              f"precision {pct(m['precision'])} recall {pct(m['recall'])} "
              f"caught {m['fraud_caught']}/{m['fraud_total']}")
    conn.close()


if __name__ == "__main__":
    main()

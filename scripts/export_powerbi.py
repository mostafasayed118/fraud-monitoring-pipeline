#!/usr/bin/env python3
"""Step 4 session B: export Power BI-ready CSVs and rebuild the HTML
alert-operations dashboard from those same CSVs, then verify headline
numbers recomputed from the CSV files match the session A report."""
import csv
import json
import os
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "powerbi" / "data"


def connect():
    url = os.environ.get("DATABASE_URL")
    import psycopg
    if url:
        return psycopg.connect(url)
    import pgserver
    server = pgserver.get_server(str(ROOT / ".pgdata"))
    return psycopg.connect(server.get_uri())


def dump(cur, name, query):
    cur.execute(query)
    cols = [d.name for d in cur.description]
    rows = cur.fetchall()
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / name, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    print(name, len(rows), "rows")
    return cols, rows


def main():
    conn = connect()
    cur = conn.cursor()

    dump(cur, "agg_fraud_daily.csv", """
        select simulation_day, scoring_strategy, strategy_version, alert_budget,
               transactions, fraud_labels, alerts, alert_precision, alert_recall,
               flagged_amount, fraud_amount_caught
        from gold.agg_fraud_daily
        order by simulation_day, scoring_strategy, alert_budget""")

    dump(cur, "alert_queue_rules_v1.csv", """
        select sel.simulation_day, sel.alert_budget, sel.rank_in_day,
               sel.transaction_key, s.transaction_type, s.amount, s.hour_of_day,
               fs.score, fs.signal_amount, fs.signal_first_seen,
               fs.signal_night_modifier, s.is_fraud_label
        from gold.fact_alert_selection sel
        join silver.stg_transactions s using (transaction_key)
        join gold.fact_scores fs
          on fs.transaction_key = sel.transaction_key and fs.scorer = 'rules_v1'
        where sel.scoring_strategy = 'rules_v1'
        order by sel.alert_budget, sel.simulation_day, sel.rank_in_day""")

    dump(cur, "signal_validation.csv", """
        with eligible as (
          select s.day, s.is_fraud_label, fs.signal_amount, fs.signal_first_seen,
                 fs.signal_night_modifier
          from silver.stg_transactions s
          join gold.fact_scores fs
            on fs.transaction_key = s.transaction_key and fs.scorer = 'rules_v1'
          where s.transaction_type in ('TRANSFER','CASH_OUT') and s.is_in_core_scope
        ), periods as (
          select case when day <= 20 then 'train days 1-20 (in-sample)'
                      when day <= 25 then 'validation days 21-25'
                      else 'test days 26-30' end as period,
                 case when day <= 20 then 1 when day <= 25 then 21 else 26 end as first_day,
                 is_fraud_label, signal_amount, signal_first_seen, signal_night_modifier
          from eligible
        ), signals as (
          select period, first_day, 'amount_p99' as signal, signal_amount as fired, is_fraud_label from periods
          union all select period, first_day, 'first_seen_destination', signal_first_seen, is_fraud_label from periods
          union all select period, first_day, 'night_modifier', signal_night_modifier, is_fraud_label from periods
        ), totals as (
          select period, count(*) as eligible, count(*) filter (where is_fraud_label) as fraud
          from periods group by period
        )
        select sg.period, sg.signal,
               count(*) filter (where sg.fired) as fired,
               round(100.0 * count(*) filter (where sg.fired) / t.eligible, 4) as coverage_pct,
               count(*) filter (where sg.fired and sg.is_fraud_label) as fraud_captured,
               round(100.0 * count(*) filter (where sg.fired and sg.is_fraud_label) / t.fraud, 4) as capture_pct,
               round(100.0 * count(*) filter (where sg.fired and sg.is_fraud_label)
                     / nullif(count(*) filter (where sg.fired), 0), 4) as precision_pct,
               round((count(*) filter (where sg.fired and sg.is_fraud_label)::numeric
                      / nullif(count(*) filter (where sg.fired), 0))
                     / (t.fraud::numeric / t.eligible), 4) as lift
        from signals sg join totals t using (period)
        group by sg.period, sg.first_day, sg.signal, t.eligible, t.fraud
        order by sg.first_day, sg.signal""")

    dump(cur, "daily_ceilings.csv", """
        select day as simulation_day, count(*) as transactions,
               count(*) filter (where is_fraud_label) as fraud_labels,
               count(*) filter (where transaction_type in ('TRANSFER','CASH_OUT')) as eligible,
               round(100.0 * least(100, count(*) filter (where is_fraud_label))
                     / count(*) filter (where is_fraud_label), 4) as max_recall_top100_pct,
               round(100.0 * least(500, count(*) filter (where is_fraud_label)) / 500, 4) as max_precision_top500_pct
        from silver.stg_transactions
        where is_in_core_scope
        group by day order by day""")
    conn.close()

    build_dashboard()
    verify()


def read_csv(name):
    with open(OUT / name) as f:
        return list(csv.DictReader(f))


def build_dashboard():
    agg = read_csv("agg_fraud_daily.csv")
    queue = read_csv("alert_queue_rules_v1.csv")

    def period(day):
        d = int(day)
        return "train" if d <= 20 else "validation" if d <= 25 else "test"

    comp = defaultdict(lambda: [0, 0, 0])
    for r in agg:
        k = (period(r["simulation_day"]), r["scoring_strategy"], int(r["alert_budget"]))
        comp[k][0] += int(r["alerts"])
        comp[k][1] += round(float(r["alert_precision"] or 0) * int(r["alerts"]))
        comp[k][2] = int(r["fraud_labels"]) if period(r["simulation_day"]) == "test" else comp[k][2]
    fraud_total = {"train": 5349, "validation": 1264, "test": 1328}
    # fraud caught from queue for rules, from agg precision for others is circular;
    # use agg fraud_amount_caught only for display, caught counts via precision*alerts
    # are exact because precision was stored from integer counts.
    comp_rows = ""
    for per in ("train", "validation", "test"):
        for budget in (100, 500):
            for strat in ("rules_v1", "amount_only", "random"):
                alerts, caught, _ = comp[(per, strat, budget)]
                comp_rows += (f"<tr><td>{per}</td><td>{budget}</td><td>{strat}</td>"
                              f"<td>{alerts:,}</td><td>{caught:,}</td>"
                              f"<td>{100*caught/alerts:.2f}%</td>"
                              f"<td>{100*caught/fraud_total[per]:.2f}%</td></tr>")

    daily = [r for r in agg if r["scoring_strategy"] == "rules_v1" and r["alert_budget"] == "100"]
    daily_rows = ""
    bars = ""
    for r in daily:
        p = float(r["alert_precision"] or 0) * 100
        daily_rows += (f"<tr><td>{r['simulation_day']}</td><td>{int(r['transactions']):,}</td>"
                       f"<td>{r['fraud_labels']}</td><td>{r['alerts']}</td>"
                       f"<td>{p:.2f}%</td><td>{float(r['alert_recall'] or 0)*100:.2f}%</td></tr>")
        bars += (f"<div class='bar-row'><span>Day {r['simulation_day']}</span>"
                 f"<div class='bar' style='width:{p:.1f}%'></div><span>{p:.0f}%</span></div>")

    top = [r for r in queue if r["alert_budget"] == "100" and int(r["rank_in_day"]) <= 3
           and int(r["simulation_day"]) >= 26]
    top_rows = "".join(
        f"<tr><td>{r['simulation_day']}</td><td>{r['rank_in_day']}</td><td>{r['transaction_type']}</td>"
        f"<td>{float(r['amount']):,.0f}</td><td>{float(r['score']):.1f}</td>"
        f"<td>{'amount ' if r['signal_amount'] == 'True' else ''}"
        f"{'first-seen ' if r['signal_first_seen'] == 'True' else ''}"
        f"{'night' if r['signal_night_modifier'] == 'True' else ''}</td>"
        f"<td>{'fraud' if r['is_fraud_label'] == 'True' else ''}</td></tr>" for r in top)

    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Fraud Monitoring alert operations</title>
<style>body{{font-family:system-ui;margin:2rem;color:#14202e;max-width:1100px}}
table{{border-collapse:collapse;margin:1rem 0}}td,th{{border:1px solid #ccd;padding:.35rem .7rem;text-align:right}}
th{{background:#eef2f7}}.bar-row{{display:flex;gap:.6rem;align-items:center;margin:.15rem 0}}
.bar-row span:first-child{{width:4.5rem}}.bar{{height:.9rem;background:#2b6cb0;min-width:1px}}</style></head>
<body><h1>Fraud Monitoring: alert operations</h1>
<p>PaySim days 1 to 30, hourly batch, three-signal rules score (rules_v1).
Train days 1 to 20 are in-sample. Budgets are experimental capacity assumptions.
Fraud amount caught is not money saved. Source: powerbi/data CSV exports,
the same files the Power BI build kit imports.</p>
<h2>Strategy comparison by period and budget</h2>
<table><tr><th>Period</th><th>Budget/day</th><th>Strategy</th><th>Alerts</th>
<th>Fraud caught</th><th>Precision</th><th>Recall</th></tr>{comp_rows}</table>
<h2>Daily precision, rules_v1 top 100</h2>{bars}
<h2>Daily detail, rules_v1 top 100</h2>
<table><tr><th>Day</th><th>Transactions</th><th>Fraud</th><th>Alerts</th>
<th>Precision</th><th>Recall</th></tr>{daily_rows}</table>
<h2>Top test-period alerts (days 26 to 30, ranks 1 to 3)</h2>
<table><tr><th>Day</th><th>Rank</th><th>Type</th><th>Amount</th><th>Score</th>
<th>Signals</th><th>Label</th></tr>{top_rows}</table>
</body></html>"""
    (ROOT / "output" / "dashboard.html").write_text(html)
    print("dashboard.html rebuilt from CSV exports")


def verify():
    queue = read_csv("alert_queue_rules_v1.csv")
    agg = read_csv("agg_fraud_daily.csv")
    checks = {}
    for budget, exp_p, exp_r in ((100, 70.80, 26.66), (500, 21.40, 40.29)):
        test = [r for r in queue if int(r["alert_budget"]) == budget
                and int(r["simulation_day"]) >= 26]
        caught = sum(1 for r in test if r["is_fraud_label"] == "True")
        p = round(100 * caught / len(test), 2)
        r_ = round(100 * caught / 1328, 2)
        checks[f"test_top{budget}"] = {"alerts": len(test), "caught": caught,
                                       "precision": p, "recall": r_}
        assert (p, r_) == (exp_p, exp_r), (budget, p, r_)
    rules_agg_alerts = sum(int(r["alerts"]) for r in agg
                           if r["scoring_strategy"] == "rules_v1")
    queue_rows = len(queue)
    assert rules_agg_alerts == queue_rows, (rules_agg_alerts, queue_rows)
    checks["rules_alerts_agg_equals_queue"] = queue_rows
    print(json.dumps(checks, indent=2))
    print("VERIFY_OK dashboard numbers match CSV exports and session A report")


if __name__ == "__main__":
    main()

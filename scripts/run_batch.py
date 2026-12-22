#!/usr/bin/env python3
"""Step 3 full hourly batch: PaySim days 1-30 by default.

One command:
  pip install -r requirements.txt
  python3 scripts/run_batch.py

Phases can run independently (Airflow uses this):
  python3 scripts/run_batch.py --phase ingest
  python3 scripts/run_batch.py --phase transform
  python3 scripts/run_batch.py --phase score
  python3 scripts/run_batch.py --phase select

Rerunning ingestion skips loaded batches and inserts nothing. Transform,
score and select rebuild their outputs deterministically, so a full rerun
produces an identical summary.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fraud_pipeline as fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--phase", default="all",
                    choices=["all", "ingest", "transform", "score", "select"])
    args = ap.parse_args()

    started = time.time()
    conn = fp.connect()
    cur = conn.cursor()
    fp.ensure_schema(cur)
    conn.commit()
    result = fp.run_phase(conn, cur, args.phase, args.days)
    conn.commit()
    summ = fp.summary(cur, args.days)
    if args.phase in ("all", "select"):
        out_dir = fp.write_outputs(cur, args.days, summ)
        print("Dashboard:", out_dir / "dashboard.html")
    print(json.dumps({"phase_result": result, "summary": summ}, indent=2))
    print(f"Total seconds: {time.time() - started:.1f}")
    conn.close()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Build a tiny synthetic PaySim-shaped zip for CI: 2 days, hourly steps,
all five types, a few fraud rows. CI cannot download the real Kaggle data,
so it proves the pipeline mechanics on this fixture instead."""
import csv
import io
import sys
import zipfile
from pathlib import Path

out = Path(sys.argv[1] if len(sys.argv) > 1 else "ci-fixture.zip")
types = ["CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"]
rows = []
n = 0
for step in range(1, 49):
    for i in range(20):
        n += 1
        typ = types[(step + i) % len(types)]
        fraud = 1 if typ in ("TRANSFER", "CASH_OUT") and i == 0 else 0
        amount = 20000000.0 if fraud and typ == "TRANSFER" else 1000.0 + 137 * i
        rows.append([step, typ, amount, f"C{100000000 + n}", amount, 0,
                     f"{'M' if typ == 'PAYMENT' else 'C'}{200000000 + (n % 50)}",
                     0, amount, fraud, 0])
buf = io.StringIO()
w = csv.writer(buf)
w.writerow(["step", "type", "amount", "nameOrig", "oldbalanceOrg",
            "newbalanceOrig", "nameDest", "oldbalanceDest", "newbalanceDest",
            "isFraud", "isFlaggedFraud"])
w.writerows(rows)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("fixture_log.csv", buf.getvalue())
print(f"wrote {out} with {len(rows)} rows")

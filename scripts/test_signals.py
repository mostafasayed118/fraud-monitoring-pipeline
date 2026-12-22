#!/usr/bin/env python3
"""Positive and negative test per step 4 signal, on synthetic rows.

Run: python3 scripts/test_signals.py
Exits non-zero on the first failure.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from step4_session_a import compute_signals, score_from

WEIGHTS = (60, 30, 10)  # test weights, shape only
CASES = [
    # (label, amount, type, first_seen, is_night, expected signals)
    ("amount fires at p99 TRANSFER", 10_000_000, "TRANSFER", False, False,
     (True, False, False)),
    ("amount fires above p99 CASH_OUT", 600_000, "CASH_OUT", False, False,
     (True, False, False)),
    ("amount does not fire below p99", 9_999_999, "TRANSFER", False, False,
     (False, False, False)),
    ("amount does not fire for ineligible type", 50_000_000, "CASH_IN",
     False, False, (False, False, False)),
    ("first-seen fires TRANSFER", 100, "TRANSFER", True, False,
     (False, True, False)),
    ("first-seen fires CASH_OUT", 100, "CASH_OUT", True, False,
     (False, True, False)),
    ("first-seen does not fire when destination seen before", 100,
     "TRANSFER", False, False, (False, False, False)),
    ("first-seen does not fire for ineligible type", 100, "PAYMENT", True,
     False, (False, False, False)),
    ("night modifier fires with amount signal", 10_000_000, "TRANSFER",
     False, True, (True, False, True)),
    ("night modifier fires with first-seen signal", 100, "CASH_OUT", True,
     True, (False, True, True)),
    ("night alone must not fire", 100, "TRANSFER", False, True,
     (False, False, False)),
    ("daytime amount has no night modifier", 10_000_000, "TRANSFER", False,
     False, (True, False, False)),
]


def main():
    failures = 0
    for label, amount, typ, first, night, expected in CASES:
        got = compute_signals(amount, typ, first, night, WEIGHTS)
        ok = got == expected
        print(f"{'PASS' if ok else 'FAIL'} {label}: got {got}, want {expected}")
        failures += 0 if ok else 1
    # Night alone adds exactly nothing to the score.
    day = score_from(50, False, False, WEIGHTS)
    night_alone = score_from(50, False,
                             compute_signals(100, "TRANSFER", False, True,
                                             WEIGHTS)[2], WEIGHTS)
    ok = day == night_alone
    print(f"{'PASS' if ok else 'FAIL'} night alone adds 0 to score")
    failures += 0 if ok else 1
    # Score stays inside 0-100 at the extremes.
    hi = score_from(100, True, True, WEIGHTS)
    lo = score_from(0, False, False, WEIGHTS)
    ok = hi == 100 and lo == 0
    print(f"{'PASS' if ok else 'FAIL'} score bounds: min {lo}, max {hi}")
    failures += 0 if ok else 1
    if failures:
        sys.exit(f"{failures} signal test(s) failed")
    print(f"All {len(CASES) + 2} signal tests passed.")


if __name__ == "__main__":
    main()

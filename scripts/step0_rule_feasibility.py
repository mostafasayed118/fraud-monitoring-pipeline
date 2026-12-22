"""Rule feasibility checks for PaySim step 0.

Diagnostic checks only. Thresholds are measured on the training period and
reported on later periods. Balance columns are not read.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


PROJECT = Path(__file__).resolve().parents[1]
INPUT = PROJECT / "data" / "paysim1.zip"
OUTPUT = PROJECT / "reports" / "step0-rule-feasibility.json"


def summarize(mask: pd.Series, frame: pd.DataFrame) -> dict:
    alerts = int(mask.sum())
    caught = int(frame.loc[mask, "isFraud"].sum())
    fraud_total = int(frame["isFraud"].sum())
    days = max(int(frame["day"].nunique()), 1)
    return {
        "alerts": alerts,
        "alerts_per_day": round(alerts / days, 2),
        "fraud_caught": caught,
        "precision_pct": round(caught / alerts * 100, 4) if alerts else None,
        "recall_pct": round(caught / fraud_total * 100, 4) if fraud_total else None,
    }


def main() -> None:
    frame = pd.read_csv(
        INPUT,
        usecols=["step", "type", "amount", "nameDest", "isFraud"],
        dtype={
            "step": "int16",
            "type": "category",
            "amount": "float64",
            "nameDest": "string",
            "isFraud": "int8",
        },
    )
    frame["day"] = ((frame["step"].astype(int) - 1) // 24) + 1
    frame["hour_of_day"] = (frame["step"].astype(int) - 1) % 24
    frame = frame[frame["day"] <= 30].copy()
    frame["dest_code"] = pd.factorize(frame["nameDest"], sort=False)[0].astype("int32")
    frame = frame.drop(columns=["nameDest"])

    dest_step = (
        frame.groupby(["dest_code", "step"], observed=True)
        .agg(step_rows=("isFraud", "size"), step_amount=("amount", "sum"))
        .reset_index()
        .sort_values(["dest_code", "step"], kind="mergesort")
        .reset_index(drop=True)
    )
    grouped = dest_step.groupby("dest_code", observed=True, sort=False)
    dest_step["dest_prior_rows"] = grouped["step_rows"].cumsum() - dest_step["step_rows"]
    dest_step["dest_prior_amount"] = grouped["step_amount"].cumsum() - dest_step["step_amount"]

    # Prior 24 completed steps, vectorized with a composite dest/step key.
    keys = dest_step["dest_code"].to_numpy(dtype=np.int64) * 1000 + dest_step["step"].to_numpy(dtype=np.int64)
    rows_cumsum = np.concatenate([[0], np.cumsum(dest_step["step_rows"].to_numpy(dtype=np.float64))])
    amount_cumsum = np.concatenate([[0], np.cumsum(dest_step["step_amount"].to_numpy(dtype=np.float64))])
    right = np.searchsorted(keys, keys, side="left")
    left = np.searchsorted(keys, keys - 24, side="left")
    dest_step["dest_prior_24h_rows"] = rows_cumsum[right] - rows_cumsum[left]
    dest_step["dest_prior_24h_amount"] = amount_cumsum[right] - amount_cumsum[left]

    frame = frame.merge(
        dest_step[
            [
                "dest_code",
                "step",
                "step_rows",
                "dest_prior_rows",
                "dest_prior_amount",
                "dest_prior_24h_rows",
                "dest_prior_24h_amount",
            ]
        ],
        on=["dest_code", "step"],
        how="left",
        validate="many_to_one",
    ).rename(columns={"step_rows": "dest_rows_current_step"})
    del dest_step

    train = frame[frame["day"] <= 20]
    validation = frame[frame["day"].between(21, 25)]
    test = frame[frame["day"].between(26, 30)]
    periods = {"train_days_1_20": train, "validation_days_21_25": validation, "test_days_26_30": test}

    thresholds = {}
    for tx_type in ["TRANSFER", "CASH_OUT"]:
        amounts = train.loc[train["type"] == tx_type, "amount"]
        thresholds[tx_type] = {
            "p99": float(amounts.quantile(0.99)),
            "p999": float(amounts.quantile(0.999)),
        }

    def amount_rule(part: pd.DataFrame, quantile: str) -> pd.Series:
        mask = pd.Series(False, index=part.index)
        for tx_type, values in thresholds.items():
            mask |= (part["type"] == tx_type) & (part["amount"] >= values[quantile])
        return mask

    rules = {
        "destination_prior_24h_rows_gte_5": lambda part: part["dest_prior_24h_rows"] >= 5,
        "destination_prior_24h_rows_gte_10": lambda part: part["dest_prior_24h_rows"] >= 10,
        "destination_current_step_rows_gte_5": lambda part: part["dest_rows_current_step"] >= 5,
        "destination_first_seen_and_transfer_or_cashout": lambda part: (
            (part["dest_prior_rows"] == 0) & part["type"].isin(["TRANSFER", "CASH_OUT"])
        ),
        "amount_gte_train_type_p99": lambda part: amount_rule(part, "p99"),
        "amount_gte_train_type_p999": lambda part: amount_rule(part, "p999"),
        "night_hour_0_to_7": lambda part: part["hour_of_day"].between(0, 7),
        "first_seen_destination_and_amount_gte_train_type_p99": lambda part: (
            (part["dest_prior_rows"] == 0) & amount_rule(part, "p99")
        ),
        "first_seen_destination_and_night_and_transfer_or_cashout": lambda part: (
            (part["dest_prior_rows"] == 0)
            & part["hour_of_day"].between(0, 7)
            & part["type"].isin(["TRANSFER", "CASH_OUT"])
        ),
        "amount_gte_train_type_p99_and_night": lambda part: (
            amount_rule(part, "p99") & part["hour_of_day"].between(0, 7)
        ),
        "transfer_or_cashout_only": lambda part: part["type"].isin(["TRANSFER", "CASH_OUT"]),
    }

    prior_bins = pd.cut(
        frame["dest_prior_rows"],
        bins=[-1, 0, 1, 4, 9, float("inf")],
        labels=["0", "1", "2_to_4", "5_to_9", "10_plus"],
    )
    prior_profile = (
        frame.groupby(prior_bins, observed=True)
        .agg(rows=("isFraud", "size"), fraud=("isFraud", "sum"))
        .assign(fraud_rate_pct=lambda x: x["fraud"] / x["rows"] * 100)
        .round(6)
        .reset_index()
        .rename(columns={"dest_prior_rows": "destination_prior_rows"})
        .to_dict("records")
    )

    result = {
        "scope": "Days 1 to 30 only. Day 31 partial tail excluded.",
        "train_amount_thresholds": thresholds,
        "destination_prior_rows_profile": prior_profile,
        "rules_by_period": {
            rule_name: {
                period_name: summarize(rule(part), part)
                for period_name, part in periods.items()
            }
            for rule_name, rule in rules.items()
        },
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

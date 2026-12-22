"""Step 0 light data check for the PaySim fraud monitoring project.

Reads the Kaggle PaySim zip and writes measured facts to JSON.
No model is trained and no balance column is used as a feature.
Balance columns are inspected only to document simulator leakage artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def repeat_profile(series: pd.Series) -> dict:
    counts = series.value_counts(dropna=False)
    total_rows = int(counts.sum())
    return {
        "unique_accounts": int(counts.size),
        "rows": total_rows,
        "accounts_seen_once": int((counts == 1).sum()),
        "accounts_seen_once_pct_of_accounts": round(float((counts == 1).mean() * 100), 4),
        "rows_from_accounts_seen_once_pct": round(float(counts[counts == 1].sum() / total_rows * 100), 4),
        "accounts_seen_2_plus": int((counts >= 2).sum()),
        "accounts_seen_5_plus": int((counts >= 5).sum()),
        "accounts_seen_10_plus": int((counts >= 10).sum()),
        "max_rows_per_account": int(counts.max()),
        "median_rows_per_account": float(counts.median()),
        "mean_rows_per_account": round(float(counts.mean()), 4),
    }


def rate_table(frame: pd.DataFrame, key: str) -> list[dict]:
    grouped = frame.groupby(key, observed=True).agg(
        rows=("isFraud", "size"),
        fraud=("isFraud", "sum"),
        amount_sum=("amount", "sum"),
        amount_median=("amount", "median"),
    )
    grouped["fraud_rate_pct"] = grouped["fraud"] / grouped["rows"] * 100
    result = []
    for name, row in grouped.iterrows():
        result.append(
            {
                key: str(name),
                "rows": int(row["rows"]),
                "fraud": int(row["fraud"]),
                "fraud_rate_pct": round(float(row["fraud_rate_pct"]), 6),
                "amount_sum": round(float(row["amount_sum"]), 2),
                "amount_median": round(float(row["amount_median"]), 2),
            }
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        default="data/paysim1.zip",
        help="Path to the Kaggle PaySim zip, relative to the project folder by default.",
    )
    parser.add_argument(
        "--output",
        default="reports/step0-data-check.json",
        help="JSON output path, relative to the project folder by default.",
    )
    args = parser.parse_args()

    project = Path(__file__).resolve().parents[1]
    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = project / input_path
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = project / output_path

    frame = pd.read_csv(
        input_path,
        dtype={
            "step": "int16",
            "type": "category",
            "amount": "float64",
            "nameOrig": "string",
            "oldbalanceOrg": "float64",
            "newbalanceOrig": "float64",
            "nameDest": "string",
            "oldbalanceDest": "float64",
            "newbalanceDest": "float64",
            "isFraud": "int8",
            "isFlaggedFraud": "int8",
        },
    )

    frame["day"] = ((frame["step"].astype(int) - 1) // 24) + 1
    frame["hour_of_day"] = (frame["step"].astype(int) - 1) % 24
    frame["origin_prefix"] = frame["nameOrig"].str.slice(0, 1)
    frame["dest_prefix"] = frame["nameDest"].str.slice(0, 1)

    steps_present = sorted(frame["step"].unique().tolist())
    expected_steps = list(range(int(frame["step"].min()), int(frame["step"].max()) + 1))
    missing_steps = sorted(set(expected_steps) - set(steps_present))

    split_masks = {
        "train_days_1_20": frame["day"].between(1, 20),
        "validation_days_21_25": frame["day"].between(21, 25),
        "test_days_26_30": frame["day"].between(26, 30),
        "after_day_30": frame["day"] > 30,
    }
    splits = {}
    for name, mask in split_masks.items():
        part = frame.loc[mask]
        splits[name] = {
            "rows": int(len(part)),
            "fraud": int(part["isFraud"].sum()),
            "fraud_rate_pct": round(float(part["isFraud"].mean() * 100), 6) if len(part) else None,
            "step_min": int(part["step"].min()) if len(part) else None,
            "step_max": int(part["step"].max()) if len(part) else None,
        }

    pair_counts = frame.groupby(["nameOrig", "nameDest"], observed=True).size()
    origin_hour_counts = frame.groupby(["nameOrig", "step"], observed=True).size()
    dest_hour_counts = frame.groupby(["nameDest", "step"], observed=True).size()
    origin_day_counts = frame.groupby(["nameOrig", "day"], observed=True).size()
    dest_day_counts = frame.groupby(["nameDest", "day"], observed=True).size()

    # Sequence feasibility: an account receives a TRANSFER, then later appears
    # as origin of a CASH_OUT. This is a data feasibility check only.
    transfer_receivers = frame.loc[frame["type"] == "TRANSFER", ["nameDest", "step"]].rename(
        columns={"nameDest": "account", "step": "transfer_step"}
    )
    cashout_senders = frame.loc[frame["type"] == "CASH_OUT", ["nameOrig", "step"]].rename(
        columns={"nameOrig": "account", "step": "cashout_step"}
    )
    first_transfer = transfer_receivers.groupby("account", observed=True)["transfer_step"].min()
    last_cashout = cashout_senders.groupby("account", observed=True)["cashout_step"].max()
    joined = pd.concat(
        [first_transfer.rename("first_transfer_step"), last_cashout.rename("last_cashout_step")],
        axis=1,
        join="inner",
    )
    sequence_accounts = int((joined["last_cashout_step"] >= joined["first_transfer_step"]).sum())

    fraud = frame["isFraud"] == 1
    leakage = {}
    checks = {
        "amount_equals_oldbalanceOrg": frame["amount"].eq(frame["oldbalanceOrg"]),
        "newbalanceOrig_equals_zero": frame["newbalanceOrig"].eq(0),
        "oldbalanceDest_equals_zero": frame["oldbalanceDest"].eq(0),
        "newbalanceDest_equals_zero": frame["newbalanceDest"].eq(0),
        "amount_over_200000": frame["amount"] > 200_000,
    }
    for name, mask in checks.items():
        leakage[name] = {
            "pct_of_fraud_rows": round(float(mask[fraud].mean() * 100), 4),
            "pct_of_legit_rows": round(float(mask[~fraud].mean() * 100), 4),
            "rows_matching": int(mask.sum()),
            "fraud_rows_matching": int((mask & fraud).sum()),
        }

    amount_quantiles = [0, 0.5, 0.9, 0.99, 0.999, 1]
    result = {
        "source": {
            "dataset": "PaySim synthetic financial dataset for fraud detection",
            "kaggle_slug": "ealaxi/paysim1",
            "input_file": input_path.name,
            "input_sha256": sha256(input_path),
            "input_bytes": input_path.stat().st_size,
        },
        "shape": {"rows": int(len(frame)), "columns": int(len(frame.columns) - 4)},
        "columns": [column for column in frame.columns if column not in {"day", "hour_of_day", "origin_prefix", "dest_prefix"}],
        "nulls": {column: int(frame[column].isna().sum()) for column in frame.columns[:11]},
        "exact_duplicate_rows": int(frame.duplicated(subset=list(frame.columns[:11])).sum()),
        "step": {
            "min": int(frame["step"].min()),
            "max": int(frame["step"].max()),
            "unique_steps": int(frame["step"].nunique()),
            "missing_steps": missing_steps,
            "rows_per_step_min": int(frame.groupby("step", observed=True).size().min()),
            "rows_per_step_median": float(frame.groupby("step", observed=True).size().median()),
            "rows_per_step_max": int(frame.groupby("step", observed=True).size().max()),
        },
        "fraud": {
            "fraud_rows": int(frame["isFraud"].sum()),
            "fraud_rate_pct": round(float(frame["isFraud"].mean() * 100), 6),
            "flagged_rows": int(frame["isFlaggedFraud"].sum()),
            "flagged_and_fraud_rows": int(((frame["isFlaggedFraud"] == 1) & fraud).sum()),
        },
        "by_type": rate_table(frame, "type"),
        "by_day": rate_table(frame, "day"),
        "by_hour_of_day": rate_table(frame, "hour_of_day"),
        "temporal_split_20_5_5": splits,
        "origin_repeat_profile": repeat_profile(frame["nameOrig"]),
        "destination_repeat_profile": repeat_profile(frame["nameDest"]),
        "origin_prefix": rate_table(frame, "origin_prefix"),
        "destination_prefix": rate_table(frame, "dest_prefix"),
        "pair_repeat_profile": {
            "unique_origin_destination_pairs": int(pair_counts.size),
            "pairs_seen_once": int((pair_counts == 1).sum()),
            "pairs_seen_once_pct": round(float((pair_counts == 1).mean() * 100), 4),
            "max_rows_per_pair": int(pair_counts.max()),
        },
        "velocity_feasibility": {
            "max_origin_rows_in_one_step": int(origin_hour_counts.max()),
            "origin_step_groups_with_2_plus_rows": int((origin_hour_counts >= 2).sum()),
            "max_destination_rows_in_one_step": int(dest_hour_counts.max()),
            "destination_step_groups_with_2_plus_rows": int((dest_hour_counts >= 2).sum()),
            "destination_step_groups_with_5_plus_rows": int((dest_hour_counts >= 5).sum()),
            "max_origin_rows_in_one_day": int(origin_day_counts.max()),
            "max_destination_rows_in_one_day": int(dest_day_counts.max()),
            "destination_day_groups_with_5_plus_rows": int((dest_day_counts >= 5).sum()),
            "accounts_receiving_transfer_then_cashout_later_or_same_step": sequence_accounts,
        },
        "amount": {
            "all_quantiles": {
                str(q): round(float(frame["amount"].quantile(q)), 2) for q in amount_quantiles
            },
            "fraud_quantiles": {
                str(q): round(float(frame.loc[fraud, "amount"].quantile(q)), 2)
                for q in amount_quantiles
            },
            "legit_quantiles": {
                str(q): round(float(frame.loc[~fraud, "amount"].quantile(q)), 2)
                for q in amount_quantiles
            },
        },
        "leakage_artifacts_documentation_only": leakage,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

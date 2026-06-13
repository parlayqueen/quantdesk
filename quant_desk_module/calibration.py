#!/usr/bin/env python3
"""Outcome grading and calibration tracking for Quant Desk."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any

from .reliability import update_source_reliability
from .research_agent import DEFAULT_DATA_DIR, ReceiptLedger, parse_probability, utc_now


CALIBRATION_FIELDS = [
    "market",
    "predicted_probability",
    "market_baseline_probability",
    "outcome",
    "probability_bucket",
    "brier_score",
    "market_baseline_brier_score",
    "brier_skill_vs_market",
    "log_loss",
    "calibration_error",
    "absolute_calibration_error",
]
OUTCOME_FIELDS = [
    "analysis_id",
    "resolved_at_utc",
    "market",
    "platform",
    "side",
    "entry_price",
    "fair_probability",
    "outcome",
    "realized_value",
    "pnl",
    "lesson",
]


def brier_score(probability: float, outcome: int) -> float:
    return (probability - outcome) ** 2


def brier_skill_score(forecast_brier: float, reference_brier: float | None) -> float | None:
    if reference_brier is None or reference_brier <= 0:
        return None
    return 1 - (forecast_brier / reference_brier)


def log_loss(probability: float, outcome: int) -> float:
    clipped = min(max(probability, 1e-9), 1 - 1e-9)
    return -(outcome * math.log(clipped) + (1 - outcome) * math.log(1 - clipped))


def probability_bucket(probability: float, bucket_size: float = 0.10) -> str:
    low = min(math.floor(probability / bucket_size) * bucket_size, 1.0 - bucket_size)
    high = low + bucket_size
    return f"{low:.2f}-{high:.2f}"


def round_optional(value: float | None, digits: int = 6) -> float | None:
    if value is None:
        return None
    return round(value, digits)


def append_csv(path: Path, fieldnames: list[str], row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists() and path.stat().st_size > 0
    if exists:
        with path.open("r", newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            existing_fields = reader.fieldnames or []
            rows = list(reader)
        if existing_fields != fieldnames:
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
                writer.writeheader()
                for existing in rows:
                    writer.writerow({field: existing.get(field, "") for field in fieldnames})
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        if not exists:
            writer.writeheader()
        writer.writerow({field: row.get(field, "") for field in fieldnames})


def load_analysis(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def grade_analysis_outcome(
    analysis: dict[str, Any],
    outcome: int,
    realized_value: float | None = None,
    lesson: str = "",
    data_dir: Path | str = DEFAULT_DATA_DIR,
) -> dict[str, Any]:
    if outcome not in {0, 1}:
        raise ValueError("outcome must be 0 or 1")
    data_path = Path(data_dir)
    fair_probability = parse_probability(analysis.get("fair_probability_base"), "fair_probability_base", required=True)
    entry_price = parse_probability(analysis.get("current_market_price"), "current_market_price", required=True)
    if fair_probability is None or entry_price is None:
        raise ValueError("analysis is missing fair_probability_base or current_market_price")

    if realized_value is None:
        realized_value = float(outcome)
    pnl = realized_value - entry_price
    row = {
        "analysis_id": analysis.get("analysis_id", ""),
        "resolved_at_utc": utc_now(),
        "market": analysis.get("market", ""),
        "platform": analysis.get("platform", ""),
        "side": analysis.get("side", ""),
        "entry_price": round(entry_price, 6),
        "fair_probability": round(fair_probability, 6),
        "outcome": outcome,
        "realized_value": round(realized_value, 6),
        "pnl": round(pnl, 6),
        "lesson": lesson,
    }
    forecast_brier = brier_score(fair_probability, outcome)
    market_brier = brier_score(entry_price, outcome)
    skill_vs_market = brier_skill_score(forecast_brier, market_brier)
    calibration_error = fair_probability - outcome
    calibration_row = {
        "market": row["market"],
        "predicted_probability": row["fair_probability"],
        "market_baseline_probability": row["entry_price"],
        "outcome": outcome,
        "probability_bucket": probability_bucket(fair_probability),
        "brier_score": round(forecast_brier, 6),
        "market_baseline_brier_score": round(market_brier, 6),
        "brier_skill_vs_market": round_optional(skill_vs_market),
        "log_loss": round(log_loss(fair_probability, outcome), 6),
        "calibration_error": round(calibration_error, 6),
        "absolute_calibration_error": round(abs(calibration_error), 6),
    }

    append_csv(data_path / "outcomes" / "resolved_markets.csv", OUTCOME_FIELDS, row)
    append_csv(data_path / "calibration" / "calibration.csv", CALIBRATION_FIELDS, calibration_row)
    reliability_update = update_source_reliability(analysis, outcome, data_path)
    receipt = ReceiptLedger(data_path / "receipts.jsonl").write_receipt(
        action="outcome_logged",
        status="logged",
        input_payload={"analysis_id": row["analysis_id"], "outcome": outcome, "lesson": lesson},
        output_payload={"outcome": row, "calibration": calibration_row, "source_reliability": reliability_update},
    )
    return {
        "ok": True,
        "outcome": row,
        "calibration": calibration_row,
        "source_reliability": reliability_update,
        "action_receipt_hash": receipt["receipt_hash"],
    }


def empty_calibration_summary() -> dict[str, Any]:
    return {
        "count": 0,
        "average_brier_score": None,
        "average_market_baseline_brier_score": None,
        "average_brier_skill_vs_market": None,
        "average_log_loss": None,
        "average_calibration_error": None,
        "average_absolute_calibration_error": None,
        "observed_rate": None,
        "bucket_summary": [],
    }


def parse_summary_float(row: dict[str, Any], key: str) -> float | None:
    try:
        value = row.get(key)
        if value in ("", None):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def average_optional(values: list[float | None]) -> float | None:
    filtered = [value for value in values if value is not None]
    if not filtered:
        return None
    return round(sum(filtered) / len(filtered), 6)


def summarize_calibration(path: Path | str = DEFAULT_DATA_DIR / "calibration" / "calibration.csv") -> dict[str, Any]:
    calibration_path = Path(path)
    if not calibration_path.exists() or calibration_path.stat().st_size == 0:
        return empty_calibration_summary()

    rows = []
    with calibration_path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            predicted_probability = parse_summary_float(row, "predicted_probability")
            outcome = parse_summary_float(row, "outcome")
            brier = parse_summary_float(row, "brier_score")
            log_loss_value = parse_summary_float(row, "log_loss")
            calibration_error = parse_summary_float(row, "calibration_error")
            if brier is None or log_loss_value is None or calibration_error is None:
                continue
            market_brier = parse_summary_float(row, "market_baseline_brier_score")
            skill = parse_summary_float(row, "brier_skill_vs_market")
            if skill is None:
                skill = brier_skill_score(brier, market_brier)
            if predicted_probability is None and outcome is not None:
                predicted_probability = outcome + calibration_error
            bucket = row.get("probability_bucket")
            if not bucket and predicted_probability is not None:
                bucket = probability_bucket(predicted_probability)
            rows.append(
                {
                    "predicted_probability": predicted_probability,
                    "outcome": outcome,
                    "probability_bucket": bucket or "unknown",
                    "brier_score": brier,
                    "market_baseline_brier_score": market_brier,
                    "brier_skill_vs_market": skill,
                    "log_loss": log_loss_value,
                    "calibration_error": calibration_error,
                    "absolute_calibration_error": parse_summary_float(row, "absolute_calibration_error")
                    or abs(calibration_error),
                }
            )
    if not rows:
        return empty_calibration_summary()

    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        buckets.setdefault(row["probability_bucket"], []).append(row)
    bucket_summary = []
    for bucket, bucket_rows in sorted(buckets.items()):
        predicted_values = [row["predicted_probability"] for row in bucket_rows if row["predicted_probability"] is not None]
        outcomes = [row["outcome"] for row in bucket_rows if row["outcome"] is not None]
        average_predicted = sum(predicted_values) / len(predicted_values) if predicted_values else None
        observed_rate = sum(outcomes) / len(outcomes) if outcomes else None
        calibration_gap = None
        if average_predicted is not None and observed_rate is not None:
            calibration_gap = average_predicted - observed_rate
        bucket_summary.append(
            {
                "probability_bucket": bucket,
                "count": len(bucket_rows),
                "average_predicted_probability": round_optional(average_predicted),
                "observed_rate": round_optional(observed_rate),
                "calibration_gap": round_optional(calibration_gap),
                "average_brier_score": round(sum(row["brier_score"] for row in bucket_rows) / len(bucket_rows), 6),
            }
        )

    outcomes = [row["outcome"] for row in rows if row["outcome"] is not None]
    return {
        "count": len(rows),
        "average_brier_score": round(sum(row["brier_score"] for row in rows) / len(rows), 6),
        "average_market_baseline_brier_score": average_optional(
            [row["market_baseline_brier_score"] for row in rows]
        ),
        "average_brier_skill_vs_market": average_optional([row["brier_skill_vs_market"] for row in rows]),
        "average_log_loss": round(sum(row["log_loss"] for row in rows) / len(rows), 6),
        "average_calibration_error": round(sum(row["calibration_error"] for row in rows) / len(rows), 6),
        "average_absolute_calibration_error": round(
            sum(row["absolute_calibration_error"] for row in rows) / len(rows),
            6,
        ),
        "observed_rate": round_optional(sum(outcomes) / len(outcomes) if outcomes else None),
        "bucket_summary": bucket_summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Log a resolved Quant Desk dry-run outcome.")
    parser.add_argument("analysis_json", type=Path, help="Analysis JSON created by scripts/run_research.py --out")
    parser.add_argument("--outcome", type=int, choices=[0, 1], required=True, help="1 if selected side won, 0 if it lost")
    parser.add_argument("--realized-value", type=float, help="Optional realized value per $1 payout contract")
    parser.add_argument("--lesson", default="", help="Short lesson learned for calibration review")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args(argv)

    result = grade_analysis_outcome(
        analysis=load_analysis(args.analysis_json),
        outcome=args.outcome,
        realized_value=args.realized_value,
        lesson=args.lesson,
        data_dir=args.data_dir,
    )
    result["summary"] = summarize_calibration(args.data_dir / "calibration" / "calibration.csv")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

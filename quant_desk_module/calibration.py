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
    "outcome",
    "brier_score",
    "log_loss",
    "calibration_error",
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


def log_loss(probability: float, outcome: int) -> float:
    clipped = min(max(probability, 1e-9), 1 - 1e-9)
    return -(outcome * math.log(clipped) + (1 - outcome) * math.log(1 - clipped))


def append_csv(path: Path, fieldnames: list[str], row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists() and path.stat().st_size > 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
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
    calibration_row = {
        "market": row["market"],
        "predicted_probability": row["fair_probability"],
        "outcome": outcome,
        "brier_score": round(brier_score(fair_probability, outcome), 6),
        "log_loss": round(log_loss(fair_probability, outcome), 6),
        "calibration_error": round(fair_probability - outcome, 6),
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


def summarize_calibration(path: Path | str = DEFAULT_DATA_DIR / "calibration" / "calibration.csv") -> dict[str, Any]:
    calibration_path = Path(path)
    if not calibration_path.exists() or calibration_path.stat().st_size == 0:
        return {"count": 0, "average_brier_score": None, "average_log_loss": None, "average_calibration_error": None}

    rows = []
    with calibration_path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            try:
                rows.append(
                    {
                        "brier_score": float(row["brier_score"]),
                        "log_loss": float(row["log_loss"]),
                        "calibration_error": float(row["calibration_error"]),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
    if not rows:
        return {"count": 0, "average_brier_score": None, "average_log_loss": None, "average_calibration_error": None}
    return {
        "count": len(rows),
        "average_brier_score": round(sum(row["brier_score"] for row in rows) / len(rows), 6),
        "average_log_loss": round(sum(row["log_loss"] for row in rows) / len(rows), 6),
        "average_calibration_error": round(sum(row["calibration_error"] for row in rows) / len(rows), 6),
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

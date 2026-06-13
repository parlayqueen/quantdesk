#!/usr/bin/env python3
"""Dependency-free validation for Quant Desk analysis artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


REQUIRED_FIELDS = [
    "analysis_id",
    "timestamp_utc",
    "market",
    "platform",
    "side",
    "current_market_price",
    "implied_probability",
    "fair_probability_base",
    "edge",
    "expected_value",
    "risk_score",
    "recommendation",
    "position_size",
    "authority_status",
    "final_decision",
    "parallel_limit",
    "execution_lane_count",
    "execution_lanes",
    "market_structure_report",
    "intelligence_report",
    "probability_edge_report",
    "risk_portfolio_report",
    "authority_receipt_report",
    "governance_report",
    "calibration_tracking",
    "receipt",
    "live_trading_allowed",
    "action_receipt_hash",
]

EXPECTED_LANE_NAMES = [
    "MARKET_STRUCTURE_REPORT",
    "INTELLIGENCE_REPORT",
    "PROBABILITY_EDGE_REPORT",
    "RISK_PORTFOLIO_REPORT",
    "AUTHORITY_RECEIPT_CALIBRATION_REPORT",
]


def _probability(value: Any) -> bool:
    return isinstance(value, (int, float)) and 0 <= float(value) <= 1


def validate_analysis(analysis: dict[str, Any]) -> dict[str, Any]:
    errors = []
    warnings = []

    for field in REQUIRED_FIELDS:
        if field not in analysis:
            errors.append(f"missing required field: {field}")

    if analysis.get("live_trading_allowed") is not False:
        errors.append("live_trading_allowed must be false")
    if not analysis.get("action_receipt_hash"):
        errors.append("action_receipt_hash is required")
    if not _probability(analysis.get("current_market_price")):
        errors.append("current_market_price must be between 0 and 1")
    if analysis.get("fair_probability_base") is not None and not _probability(analysis.get("fair_probability_base")):
        errors.append("fair_probability_base must be between 0 and 1 or null")
    if analysis.get("execution_lane_count") is not None and analysis.get("execution_lane_count") != 5:
        errors.append("execution_lane_count must be 5")
    if analysis.get("parallel_limit") is not None and analysis.get("parallel_limit") != 5:
        errors.append("parallel_limit must be 5")

    lanes = analysis.get("execution_lanes")
    if lanes is not None:
        if not isinstance(lanes, list):
            errors.append("execution_lanes must be a list")
        elif len(lanes) != 5:
            errors.append("execution_lanes must contain exactly 5 lanes")
        else:
            lane_names = [lane.get("name") for lane in lanes if isinstance(lane, dict)]
            if lane_names != EXPECTED_LANE_NAMES:
                errors.append("execution_lanes do not match the v4 lane contract")
            for index, lane in enumerate(lanes, start=1):
                if not isinstance(lane, dict):
                    errors.append(f"execution lane {index} must be an object")
                    continue
                if lane.get("lane") != index:
                    errors.append(f"execution lane {index} has wrong lane number")
                if not isinstance(lane.get("report"), dict):
                    errors.append(f"execution lane {index} missing report object")

    for report_field in [
        "market_structure_report",
        "intelligence_report",
        "probability_edge_report",
        "risk_portfolio_report",
        "authority_receipt_report",
        "governance_report",
        "calibration_tracking",
        "receipt",
    ]:
        if report_field in analysis and not isinstance(analysis.get(report_field), dict):
            errors.append(f"{report_field} must be an object")

    readiness = analysis.get("readiness_gates") or {}
    for gate in [
        "market_intake_works",
        "resolution_criteria_are_parsed",
        "evidence_sources_are_logged",
        "ev_calculations_are_tested",
        "kelly_sizing_is_capped",
        "dry_run_results_are_tracked",
        "human_approval_gate_exists",
        "loss_limits_are_enforced",
        "five_execution_lanes_are_generated",
        "advanced_governance_reports_are_generated",
        "every_action_writes_a_receipt",
    ]:
        if readiness.get(gate) is not True:
            warnings.append(f"readiness gate not true: {gate}")

    return {"ok": not errors, "errors": errors, "warnings": warnings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a Quant Desk analysis JSON artifact.")
    parser.add_argument("analysis_json", type=Path)
    args = parser.parse_args(argv)
    with args.analysis_json.open("r", encoding="utf-8") as handle:
        analysis = json.load(handle)
    result = validate_analysis(analysis)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

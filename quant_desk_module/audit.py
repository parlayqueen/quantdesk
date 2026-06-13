#!/usr/bin/env python3
"""Audit Quant Desk analysis artifacts against the receipt ledger."""

from __future__ import annotations

import argparse
import copy
import csv
import json
from pathlib import Path
from typing import Any

from .receipts import verify_receipt_chain
from .research_agent import DEFAULT_DATA_DIR, DECISION_RECEIPT_FIELDS, sha256_payload
from .validator import validate_analysis


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("analysis artifact must be a JSON object")
    return data


def iter_receipts(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    receipts = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            raw = line.strip()
            if not raw:
                continue
            try:
                receipt = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(receipt, dict):
                receipts.append(receipt)
    return receipts


def index_receipts(receipts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(receipt["receipt_hash"]): receipt
        for receipt in receipts
        if isinstance(receipt.get("receipt_hash"), str)
    }


def audit_action_receipt_coverage(
    analysis: dict[str, Any],
    receipt_lookup: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    coverage: list[dict[str, Any]] = []
    action_receipts = analysis.get("action_receipts")

    if not isinstance(action_receipts, list) or not action_receipts:
        return coverage, ["action_receipts must be a non-empty list"]

    seen_hashes: set[str] = set()
    for index, item in enumerate(action_receipts, start=1):
        if not isinstance(item, dict):
            errors.append(f"action_receipts[{index}] must be an object")
            continue
        action = item.get("action")
        receipt_hash = item.get("receipt_hash")
        record = {
            "index": index,
            "action": action,
            "receipt_hash": receipt_hash,
            "found": False,
            "ledger_action": None,
        }
        coverage.append(record)

        if not isinstance(action, str) or not action:
            errors.append(f"action_receipts[{index}] action is missing")
        if not isinstance(receipt_hash, str) or not receipt_hash:
            errors.append(f"action_receipts[{index}] receipt_hash is missing")
            continue
        if receipt_hash in seen_hashes:
            errors.append(f"duplicate action receipt hash: {receipt_hash}")
        seen_hashes.add(receipt_hash)

        receipt = receipt_lookup.get(receipt_hash)
        if receipt is None:
            errors.append(f"action receipt not found in ledger: {action or index}")
            continue
        record["found"] = True
        record["ledger_action"] = receipt.get("action")
        if receipt.get("action") != action:
            errors.append(f"action receipt ledger action mismatch: {action or index}")

    final_hash = analysis.get("action_receipt_hash")
    if isinstance(final_hash, str) and final_hash:
        if not any(item.get("receipt_hash") == final_hash for item in action_receipts if isinstance(item, dict)):
            errors.append("analysis action_receipt_hash is not listed in action_receipts")

    return coverage, errors


def load_decision_receipt_rows(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    if not path.exists():
        return [], []
    with path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = []
        for row in reader:
            normalized = {field: row.get(field, "") for field in DECISION_RECEIPT_FIELDS}
            overflow = row.get(None)
            if overflow and not normalized["ledger_receipt_hash"]:
                normalized["ledger_receipt_hash"] = overflow[-1]
            rows.append(normalized)
    return fieldnames, rows


def audit_decision_receipt_csv(
    analysis: dict[str, Any],
    decision_receipts_path: Path,
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    fieldnames, rows = load_decision_receipt_rows(decision_receipts_path)
    expected_analysis_id = analysis.get("analysis_id")
    expected_receipt_hash = analysis.get("action_receipt_hash")
    matching_rows = [
        row
        for row in rows
        if row.get("receipt_id") == expected_analysis_id
        and row.get("ledger_receipt_hash") == expected_receipt_hash
    ]

    if not decision_receipts_path.exists():
        errors.append("decision receipt csv is missing")
    elif fieldnames != DECISION_RECEIPT_FIELDS:
        errors.append("decision receipt csv header does not match expected fields")
    if not matching_rows:
        errors.append("decision receipt row not found for analysis receipt")

    if matching_rows:
        row = matching_rows[-1]
        checks = {
            "decision_matches": row.get("decision") == analysis.get("final_decision"),
            "authority_status_matches": row.get("authority_status") == analysis.get("authority_status"),
            "market_matches": row.get("market") == analysis.get("market"),
        }
        for name, passed in checks.items():
            if not passed:
                errors.append(f"decision receipt csv {name} failed")
    else:
        checks = {}

    return {
        "path": str(decision_receipts_path),
        "exists": decision_receipts_path.exists(),
        "header": fieldnames,
        "expected_header": DECISION_RECEIPT_FIELDS,
        "header_ok": fieldnames == DECISION_RECEIPT_FIELDS,
        "row_count": len(rows),
        "matching_row_count": len(matching_rows),
        "checks": checks,
    }, errors


def normalize_analysis_for_research_receipt(analysis: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the payload shape that was hashed before the receipt existed.

    The research receipt hash is written into the final analysis after the
    receipt is appended, so those circular fields cannot be part of the receipt
    output hash. This normalization removes only that post-receipt overlay.
    """
    normalized = copy.deepcopy(analysis)
    receipt_hash = normalized.pop("action_receipt_hash", None)

    action_receipts = normalized.get("action_receipts")
    if isinstance(action_receipts, list):
        normalized["action_receipts"] = [
            item
            for item in action_receipts
            if not (
                isinstance(item, dict)
                and item.get("action") == "research_score"
                and item.get("receipt_hash") == receipt_hash
            )
        ]

    readiness = normalized.get("readiness_gates")
    if isinstance(readiness, dict) and "every_action_writes_a_receipt" in readiness:
        readiness["every_action_writes_a_receipt"] = False

    receipt = normalized.get("receipt")
    if isinstance(receipt, dict):
        receipt["ledger_receipt_hash"] = None

    authority_report = normalized.get("authority_receipt_report")
    if isinstance(authority_report, dict):
        authority_receipt = authority_report.get("receipt")
        if isinstance(authority_receipt, dict):
            authority_receipt["ledger_receipt_hash"] = None

    lanes = normalized.get("execution_lanes")
    if isinstance(lanes, list) and len(lanes) >= 5 and isinstance(lanes[4], dict):
        lane_report = lanes[4].get("report")
        if isinstance(lane_report, dict):
            lane_receipt = lane_report.get("receipt")
            if isinstance(lane_receipt, dict):
                lane_receipt["ledger_receipt_hash"] = None

    return normalized


def audit_analysis(
    analysis_path: Path | str,
    receipts_path: Path | str = DEFAULT_DATA_DIR / "receipts.jsonl",
    decision_receipts_path: Path | str | None = None,
) -> dict[str, Any]:
    analysis_file = Path(analysis_path)
    receipt_file = Path(receipts_path)
    decision_receipt_file = (
        Path(decision_receipts_path)
        if decision_receipts_path is not None
        else receipt_file.parent / "receipts" / "decision_receipts.csv"
    )
    errors: list[str] = []

    try:
        analysis = load_json(analysis_file)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "analysis_path": str(analysis_file),
            "receipts_path": str(receipt_file),
            "decision_receipts_path": str(decision_receipt_file),
            "errors": [f"could not load analysis artifact: {exc}"],
            "warnings": [],
        }

    structural = validate_analysis(analysis)
    if not structural["ok"]:
        errors.extend(structural["errors"])

    chain = verify_receipt_chain(receipt_file)
    if not chain["ok"]:
        errors.append("receipt chain verification failed")

    receipts = iter_receipts(receipt_file)
    receipt_lookup = index_receipts(receipts)
    action_coverage, action_errors = audit_action_receipt_coverage(analysis, receipt_lookup)
    errors.extend(action_errors)
    decision_receipt_csv, decision_errors = audit_decision_receipt_csv(analysis, decision_receipt_file)
    errors.extend(decision_errors)

    action_receipt_hash = analysis.get("action_receipt_hash")
    if not isinstance(action_receipt_hash, str) or not action_receipt_hash:
        errors.append("analysis action_receipt_hash is missing")

    matching_receipt = None
    if action_receipt_hash:
        matching_receipt = receipt_lookup.get(action_receipt_hash)
        if matching_receipt is None:
            errors.append("analysis action_receipt_hash not found in receipt ledger")

    normalized_hash = None
    output_hash_matches = False
    if matching_receipt is not None:
        if matching_receipt.get("action") != "research_score":
            errors.append("analysis action receipt is not a research_score receipt")
        normalized_hash = sha256_payload(normalize_analysis_for_research_receipt(analysis))
        output_hash_matches = matching_receipt.get("output_hash") == normalized_hash
        if not output_hash_matches:
            errors.append("analysis output_hash does not match research receipt")

    return {
        "ok": not errors,
        "analysis_path": str(analysis_file),
        "receipts_path": str(receipt_file),
        "decision_receipts_path": str(decision_receipt_file),
        "errors": errors,
        "warnings": structural.get("warnings", []),
        "structural_validation": structural,
        "receipt_chain": chain,
        "action_receipt_coverage": action_coverage,
        "decision_receipt_csv": decision_receipt_csv,
        "action_receipt_hash": action_receipt_hash,
        "receipt_found": matching_receipt is not None,
        "receipt_action": matching_receipt.get("action") if matching_receipt else None,
        "normalized_output_hash": normalized_hash,
        "receipt_output_hash_matches": output_hash_matches,
        "live_trading_allowed": analysis.get("live_trading_allowed"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit a Quant Desk analysis against its receipt ledger.")
    parser.add_argument("analysis_json", type=Path)
    parser.add_argument("--receipts", type=Path, default=DEFAULT_DATA_DIR / "receipts.jsonl")
    parser.add_argument("--decision-receipts", type=Path)
    args = parser.parse_args(argv)
    result = audit_analysis(args.analysis_json, args.receipts, args.decision_receipts)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

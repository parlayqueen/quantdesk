#!/usr/bin/env python3
"""Receipt verification helpers for Quant Desk."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .research_agent import DEFAULT_DATA_DIR, sha256_payload


def recompute_receipt_hash(receipt: dict[str, Any]) -> str:
    payload = dict(receipt)
    payload.pop("receipt_hash", None)
    return sha256_payload(payload)


def verify_receipt_chain(path: Path | str = DEFAULT_DATA_DIR / "receipts.jsonl") -> dict[str, Any]:
    receipt_path = Path(path)
    failures: list[dict[str, Any]] = []
    checked_count = 0
    previous_hash = "GENESIS"
    last_hash = "GENESIS"

    if not receipt_path.exists():
        return {
            "ok": False,
            "path": str(receipt_path),
            "checked_count": 0,
            "last_receipt_hash": None,
            "failures": [{"line": 0, "error": "receipt file does not exist"}],
        }

    with receipt_path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            raw = line.strip()
            if not raw:
                continue
            try:
                receipt = json.loads(raw)
            except json.JSONDecodeError as exc:
                failures.append({"line": line_number, "error": f"invalid json: {exc.msg}"})
                continue

            checked_count += 1
            recorded_hash = receipt.get("receipt_hash")
            if not recorded_hash:
                failures.append({"line": line_number, "error": "missing receipt_hash"})
                continue

            expected_hash = recompute_receipt_hash(receipt)
            if recorded_hash != expected_hash:
                failures.append(
                    {
                        "line": line_number,
                        "receipt_id": receipt.get("receipt_id"),
                        "error": "receipt_hash mismatch",
                        "expected": expected_hash,
                        "actual": recorded_hash,
                    }
                )

            if receipt.get("prior_receipt_hash") != previous_hash:
                failures.append(
                    {
                        "line": line_number,
                        "receipt_id": receipt.get("receipt_id"),
                        "error": "prior_receipt_hash mismatch",
                        "expected": previous_hash,
                        "actual": receipt.get("prior_receipt_hash"),
                    }
                )

            previous_hash = recorded_hash
            last_hash = recorded_hash

    return {
        "ok": not failures and checked_count > 0,
        "path": str(receipt_path),
        "checked_count": checked_count,
        "last_receipt_hash": last_hash if checked_count else None,
        "failures": failures,
    }

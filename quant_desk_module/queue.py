#!/usr/bin/env python3
"""Review-only opportunity queue helpers."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from .research_agent import DEFAULT_DATA_DIR, ReceiptLedger, utc_now


QUEUE_FIELDS = [
    "queued_at_utc",
    "market",
    "platform",
    "current_price",
    "liquidity",
    "opportunity_score",
    "scanner_label",
    "status",
    "next_step",
]


def load_scan_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    if path.suffix.lower() == ".json":
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return [row for row in data if isinstance(row, dict)]
        return []
    with path.open("r", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build_review_queue(
    scan_path: Path | str = DEFAULT_DATA_DIR / "polymarket_opportunities.json",
    queue_path: Path | str = DEFAULT_DATA_DIR / "opportunities" / "opportunity_queue.csv",
    data_dir: Path | str = DEFAULT_DATA_DIR,
    minimum_score: float = 55,
) -> dict[str, Any]:
    rows = load_scan_rows(Path(scan_path))
    queued = []
    for row in rows:
        try:
            score = float(row.get("opportunity_score", 0) or 0)
        except ValueError:
            score = 0
        if score < minimum_score:
            continue
        queued.append(
            {
                "queued_at_utc": utc_now(),
                "market": row.get("market", ""),
                "platform": row.get("platform", "Polymarket"),
                "current_price": row.get("current_price", row.get("price", "")),
                "liquidity": row.get("liquidity", ""),
                "opportunity_score": score,
                "scanner_label": row.get("scanner_label", ""),
                "status": "REVIEW_ONLY",
                "next_step": "run_research_with_resolution_criteria_and_sources",
            }
        )

    queue_file = Path(queue_path)
    queue_file.parent.mkdir(parents=True, exist_ok=True)
    with queue_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=QUEUE_FIELDS)
        writer.writeheader()
        writer.writerows(queued)

    receipt = ReceiptLedger(Path(data_dir) / "receipts.jsonl").write_receipt(
        action="review_queue_built",
        status="built",
        input_payload={"scan_path": str(scan_path), "minimum_score": minimum_score},
        output_payload={"queue_path": str(queue_file), "queued_count": len(queued)},
    )
    return {
        "ok": True,
        "scan_path": str(scan_path),
        "queue_path": str(queue_file),
        "queued_count": len(queued),
        "live_trading_allowed": False,
        "action_receipt_hash": receipt["receipt_hash"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a review-only opportunity queue from scanner output.")
    parser.add_argument("--scan", type=Path, default=DEFAULT_DATA_DIR / "polymarket_opportunities.json")
    parser.add_argument("--queue", type=Path, default=DEFAULT_DATA_DIR / "opportunities" / "opportunity_queue.csv")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--minimum-score", type=float, default=55)
    args = parser.parse_args(argv)
    result = build_review_queue(args.scan, args.queue, args.data_dir, args.minimum_score)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

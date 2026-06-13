#!/usr/bin/env python3
"""Source reliability updates from resolved dry-run outcomes."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from .research_agent import DEFAULT_DATA_DIR


FIELDS = [
    "source",
    "total_forecasts",
    "wins",
    "losses",
    "false_positive_rate",
    "false_negative_rate",
    "reliability_score",
]


def _read_rows(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists() or path.stat().st_size == 0:
        return {}
    rows: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            source = row.get("source", "")
            if source:
                rows[source] = row
    return rows


def _write_rows(path: Path, rows: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for source in sorted(rows):
            writer.writerow({field: rows[source].get(field, "") for field in FIELDS})


def update_source_reliability(
    analysis: dict[str, Any],
    outcome: int,
    data_dir: Path | str = DEFAULT_DATA_DIR,
) -> dict[str, Any]:
    if outcome not in {0, 1}:
        raise ValueError("outcome must be 0 or 1")
    path = Path(data_dir) / "reliability" / "source_reliability.csv"
    rows = _read_rows(path)
    updated = []
    sources = analysis.get("evidence_sources") or []

    for source_record in sources:
        source = str(source_record.get("source") or source_record.get("url") or "").strip()
        if not source:
            continue
        existing = rows.get(
            source,
            {
                "source": source,
                "total_forecasts": "0",
                "wins": "0",
                "losses": "0",
                "false_positive_rate": "0",
                "false_negative_rate": "0",
                "reliability_score": "0",
            },
        )
        total = int(float(existing.get("total_forecasts") or 0)) + 1
        wins = int(float(existing.get("wins") or 0)) + (1 if outcome == 1 else 0)
        losses = int(float(existing.get("losses") or 0)) + (1 if outcome == 0 else 0)
        false_positive_rate = losses / total if total else 0.0
        false_negative_rate = 0.0
        reliability_score = 100 * wins / total if total else 0.0
        rows[source] = {
            "source": source,
            "total_forecasts": total,
            "wins": wins,
            "losses": losses,
            "false_positive_rate": round(false_positive_rate, 6),
            "false_negative_rate": round(false_negative_rate, 6),
            "reliability_score": round(reliability_score, 2),
        }
        updated.append(rows[source])

    _write_rows(path, rows)
    return {"path": str(path), "updated_count": len(updated), "updated_sources": updated}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update source reliability from an analysis JSON and outcome.")
    parser.add_argument("analysis_json", type=Path)
    parser.add_argument("--outcome", type=int, choices=[0, 1], required=True)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args(argv)

    with args.analysis_json.open("r", encoding="utf-8") as handle:
        analysis = json.load(handle)
    print(json.dumps(update_source_reliability(analysis, args.outcome, args.data_dir), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

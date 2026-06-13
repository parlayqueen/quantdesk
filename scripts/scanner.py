#!/usr/bin/env python3

import csv
import json
import math
from datetime import UTC, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data"
OUT_DIR.mkdir(exist_ok=True)

print()
print("QUANT DESK LOCAL SCANNER")
print("------------------")
print()

markets = [
    {"market": "Bitcoin > 120k", "current_price": 0.42, "volume": 250000, "liquidity": 55000},
    {"market": "ETH ETF Approval", "current_price": 0.37, "volume": 90000, "liquidity": 21000},
    {"market": "Fed Rate Cut", "current_price": 0.61, "volume": 140000, "liquidity": 35000},
]

rows = []
for market in markets:
    price = market["current_price"]
    price_extreme_score = 1 - abs(price - 0.5) * 2
    activity_score = min(math.log10(market["volume"] + market["liquidity"] + 10) / 6, 1)
    opportunity_score = round((price_extreme_score * 55) + (activity_score * 45), 2)
    if opportunity_score >= 70:
        label = "REVIEW_HIGH"
    elif opportunity_score >= 55:
        label = "REVIEW_MEDIUM"
    else:
        label = "LOW_PRIORITY"
    rows.append(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "market": market["market"],
            "platform": "LOCAL_DEMO",
            "current_price": price,
            "implied_probability": round(price * 100, 2),
            "volume": market["volume"],
            "liquidity": market["liquidity"],
            "opportunity_score": opportunity_score,
            "scanner_label": label,
        }
    )

rows.sort(key=lambda item: item["opportunity_score"], reverse=True)
for row in rows:
    print(f'{row["opportunity_score"]:>6} | {row["current_price"]:<5} | {row["scanner_label"]:<13} | {row["market"]}')

csv_path = OUT_DIR / "polymarket_opportunities.csv"
json_path = OUT_DIR / "polymarket_opportunities.json"
with csv_path.open("w", newline="", encoding="utf-8") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
json_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")

print()
print(f"Saved: {csv_path}")
print(f"Saved: {json_path}")

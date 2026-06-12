#!/usr/bin/env python3

from datetime import datetime, UTC
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_desk_module.research_agent import (  # noqa: E402
    DEFAULT_DATA_DIR,
    ReceiptLedger,
    classify_recommendation,
)

market = input("Market: ")
price = input("Price: ")
fair = input("Fair Probability: ")

edge = float(fair) - float(price)
rec = classify_recommendation(edge)

with open("data/opportunities.csv", "a") as f:
    f.write(f"{datetime.now(UTC).date()},{market},{price},{fair},{edge},{rec}\n")

receipt = ReceiptLedger(DEFAULT_DATA_DIR / "receipts.jsonl").write_receipt(
    action="manual_opportunity_log",
    status="logged",
    input_payload={"market": market, "price": price, "fair_probability": fair},
    output_payload={
        "market": market,
        "price": float(price),
        "fair_probability": float(fair),
        "edge": edge,
        "recommendation": rec,
        "live_trading_allowed": False,
    },
)

print("Logged as research/dry-run only.")
print("Receipt:", receipt["receipt_hash"])

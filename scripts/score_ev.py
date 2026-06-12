#!/usr/bin/env python3

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_desk_module.research_agent import (  # noqa: E402
    DEFAULT_DATA_DIR,
    ReceiptLedger,
    calculate_ev_percent,
    calculate_expected_value,
    calculate_kelly_fraction,
    classify_recommendation,
)


if __name__ == "__main__":
    market_price = float(input("Current market price, example 0.42: "))
    fair_probability = float(input("Fair probability estimate, example 0.55: "))
    max_kelly_fraction = float(input("Max Kelly fraction cap, example 0.03: ") or "0.03")

    ev = calculate_expected_value(fair_probability, market_price)
    ev_percent = calculate_ev_percent(ev, market_price)
    kelly = calculate_kelly_fraction(fair_probability, market_price, max_kelly_fraction)
    recommendation = classify_recommendation(ev)
    output = {
        "market_price": market_price,
        "fair_probability": fair_probability,
        "expected_value": round(ev, 4),
        "expected_value_percent": None if ev_percent is None else round(ev_percent, 4),
        "kelly": kelly,
        "recommendation": recommendation,
        "live_trading_allowed": False,
    }
    receipt = ReceiptLedger(DEFAULT_DATA_DIR / "receipts.jsonl").write_receipt(
        action="ev_score_cli",
        status="completed",
        input_payload={
            "market_price": market_price,
            "fair_probability": fair_probability,
            "max_kelly_fraction": max_kelly_fraction,
        },
        output_payload=output,
    )

    print()
    print("EXPECTED VALUE:", output["expected_value"])
    print("EV%:", output["expected_value_percent"])
    print("EDGE:", round(ev * 100, 2), "%")
    print("KELLY RAW:", kelly["raw_fraction"])
    print("KELLY CAPPED:", kelly["capped_fraction"])
    print("RECOMMENDATION:", recommendation)
    print("LIVE TRADING:", "DISABLED")
    print("RECEIPT:", receipt["receipt_hash"])

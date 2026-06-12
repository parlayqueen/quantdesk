#!/usr/bin/env python3

import csv
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, UTC
from pathlib import Path

BASE_URL = "https://gamma-api.polymarket.com/markets"
OUT_DIR = Path("data")
OUT_DIR.mkdir(exist_ok=True)

def fetch_markets(limit=100):
    params = {
        "active": "true",
        "closed": "false",
        "limit": str(limit),
    }
    url = BASE_URL + "?" + urllib.parse.urlencode(params)

    with urllib.request.urlopen(url, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))

def safe_float(value, default=None):
    try:
        if value in ("", None):
            return default
        return float(value)
    except Exception:
        return default

def extract_price(market):
    candidates = [
        market.get("lastTradePrice"),
        market.get("lastTradePriceYes"),
        market.get("bestAsk"),
        market.get("bestBid"),
    ]

    for c in candidates:
        price = safe_float(c)
        if price is not None and 0 < price < 1:
            return price

    outcomes = market.get("outcomePrices")
    if isinstance(outcomes, str):
        try:
            outcomes = json.loads(outcomes)
        except Exception:
            outcomes = None

    if isinstance(outcomes, list) and outcomes:
        price = safe_float(outcomes[0])
        if price is not None and 0 < price < 1:
            return price

    return None

def score_market(market):
    title = market.get("question") or market.get("title") or "UNKNOWN_MARKET"
    price = extract_price(market)

    volume = safe_float(market.get("volume"), 0) or 0
    liquidity = safe_float(market.get("liquidity"), 0) or 0

    if price is None:
        return None

    # Scanner heuristic, not a trade signal.
    # Looks for markets with tradable prices, decent activity, and possible inefficiency zones.
    price_extreme_score = 1 - abs(price - 0.5) * 2
    activity_score = min(math.log10(volume + liquidity + 10) / 6, 1)

    opportunity_score = round((price_extreme_score * 55) + (activity_score * 45), 2)

    if opportunity_score >= 70:
        label = "REVIEW_HIGH"
    elif opportunity_score >= 55:
        label = "REVIEW_MEDIUM"
    else:
        label = "LOW_PRIORITY"

    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "market": title,
        "platform": "Polymarket",
        "current_price": price,
        "implied_probability": round(price * 100, 2),
        "volume": volume,
        "liquidity": liquidity,
        "opportunity_score": opportunity_score,
        "scanner_label": label,
        "market_id": market.get("id"),
        "slug": market.get("slug"),
        "end_date": market.get("endDate"),
    }

def main():
    markets = fetch_markets(limit=100)
    rows = []

    for market in markets:
        scored = score_market(market)
        if scored:
            rows.append(scored)

    rows.sort(key=lambda r: r["opportunity_score"], reverse=True)

    csv_path = OUT_DIR / "polymarket_opportunities.csv"
    json_path = OUT_DIR / "polymarket_opportunities.json"

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [
            "timestamp","market","platform","current_price","implied_probability",
            "volume","liquidity","opportunity_score","scanner_label","market_id","slug","end_date"
        ])
        writer.writeheader()
        writer.writerows(rows)

    json_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    print(f"Scanned markets: {len(markets)}")
    print(f"Scored markets: {len(rows)}")
    print()
    print("Top opportunities:")
    for r in rows[:10]:
        print(f'{r["opportunity_score"]:>6} | {r["current_price"]:<5} | {r["scanner_label"]:<13} | {r["market"][:80]}')

    print()
    print(f"Saved: {csv_path}")
    print(f"Saved: {json_path}")

if __name__ == "__main__":
    main()

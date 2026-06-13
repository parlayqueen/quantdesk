#!/usr/bin/env python3

import csv
import json
import math
import re
import urllib.parse
import urllib.request
from datetime import datetime, UTC
from pathlib import Path

BASE_URL = "https://gamma-api.polymarket.com/markets"
OUT_DIR = Path("data")
OUT_DIR.mkdir(exist_ok=True)
USER_AGENT = "Mozilla/5.0 QuantDeskResearchScanner/1.0"
OUTPUT_FIELDS = [
    "timestamp",
    "market",
    "platform",
    "current_price",
    "implied_probability",
    "volume",
    "volume_24hr",
    "volume_1wk",
    "liquidity",
    "liquidity_clob",
    "open_interest",
    "best_bid",
    "best_ask",
    "spread",
    "activity_score",
    "liquidity_score",
    "open_interest_score",
    "spread_score",
    "order_acceptance_score",
    "resolution_quality_score",
    "price_zone_score",
    "market_quality_score",
    "event_risk_penalty",
    "price_move_penalty",
    "base_opportunity_score",
    "cluster_key",
    "cluster_rank",
    "cluster_penalty",
    "opportunity_score",
    "scanner_label",
    "scoring_notes",
    "market_id",
    "slug",
    "end_date",
    "enable_order_book",
    "accepting_orders",
    "one_day_price_change",
    "one_week_price_change",
]

def fetch_markets(limit=100):
    params = {
        "active": "true",
        "closed": "false",
        "limit": str(limit),
        "order": "volume_24hr",
        "ascending": "false",
    }
    url = BASE_URL + "?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))
    if isinstance(data, dict) and isinstance(data.get("markets"), list):
        return data["markets"]
    return data

def safe_float(value, default=None):
    try:
        if value in ("", None):
            return default
        return float(value)
    except Exception:
        return default

def safe_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)

def clamp(value, low=0, high=100):
    return max(low, min(high, value))

def log_score(value, scale):
    if value <= 0:
        return 0
    return clamp((math.log10(value + 1) / scale) * 100)

def contains_any(text, tokens):
    lowered = text.lower()
    return any(token in lowered for token in tokens)

def label_for_score(score):
    if score >= 75:
        return "REVIEW_HIGH"
    if score >= 60:
        return "REVIEW_MEDIUM"
    return "LOW_PRIORITY"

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

def price_zone_score(price):
    if price <= 0.03 or price >= 0.97:
        return 10
    if price <= 0.08 or price >= 0.92:
        return 35
    if price <= 0.25 or price >= 0.75:
        return 70
    return 85

def extract_spread(market):
    spread = safe_float(market.get("spread"))
    if spread is not None and spread >= 0:
        return spread
    bid = safe_float(market.get("bestBid"))
    ask = safe_float(market.get("bestAsk"))
    if bid is not None and ask is not None and ask >= bid:
        return ask - bid
    return None

def spread_quality_score(spread):
    if spread is None:
        return 45
    if spread <= 0.01:
        return 100
    if spread <= 0.02:
        return 90
    if spread <= 0.03:
        return 75
    if spread <= 0.05:
        return 55
    if spread <= 0.10:
        return 25
    return 5

def price_move_penalty(market):
    one_day = abs(safe_float(market.get("oneDayPriceChange"), 0) or 0)
    one_week = abs(safe_float(market.get("oneWeekPriceChange"), 0) or 0)
    penalty = 0
    if one_day >= 0.20:
        penalty += 20
    elif one_day >= 0.10:
        penalty += 12
    elif one_day >= 0.05:
        penalty += 6
    if one_week >= 0.40:
        penalty += 18
    elif one_week >= 0.25:
        penalty += 10
    elif one_week >= 0.15:
        penalty += 5
    return clamp(penalty, 0, 35)

def quality_profile(market, title, liquidity, volume_24hr, spread):
    description = str(market.get("description") or "")
    resolution_source = str(market.get("resolutionSource") or "")
    slug = str(market.get("slug") or "")
    text = " ".join([title, description, resolution_source, slug])
    notes = []

    resolution_quality = 30
    if len(description) >= 100:
        resolution_quality += 10
    if len(description) >= 300:
        resolution_quality += 10
    if market.get("endDate"):
        resolution_quality += 10
    if re.search(r"\b(resolve|resolves|resolution)\b", description, flags=re.IGNORECASE):
        resolution_quality += 10
    if contains_any(description + " " + resolution_source, ["official", "filing", "government", "court", "fifa", "nba", "nhl", "company", "credible reporting"]):
        resolution_quality += 15
    if resolution_source:
        resolution_quality += 10
    resolution_quality = clamp(resolution_quality)

    penalty = 0
    if contains_any(text, ["before gta vi", "before grand theft auto"]):
        penalty += 35
        notes.append("relative_event_chain")
    if contains_any(text, ["50-50", "50/50"]):
        penalty += 20
        notes.append("fallback_50_50_resolution")
    if contains_any(text, ["jesus christ return", "rapture", "miracle", "alien invasion"]):
        penalty += 30
        notes.append("supernatural_or_unverifiable_language")
    if not resolution_source and not contains_any(description, ["official", "credible reporting", "source"]):
        penalty += 15
        notes.append("weak_resolution_source")
    if safe_bool(market.get("restricted")):
        penalty += 10
        notes.append("restricted_market")
    if not safe_bool(market.get("enableOrderBook")):
        penalty += 10
        notes.append("order_book_disabled_or_unknown")
    accepting_orders = market.get("acceptingOrders")
    if accepting_orders is None:
        penalty += 8
        notes.append("accepting_orders_unknown")
    elif not safe_bool(accepting_orders):
        penalty += 20
        notes.append("not_accepting_orders")
    if liquidity < 1000:
        penalty += 15
        notes.append("thin_liquidity")
    if volume_24hr < 100:
        penalty += 10
        notes.append("low_recent_volume")
    if spread is None:
        penalty += 8
        notes.append("spread_missing")
    elif spread > 0.05:
        penalty += 15
        notes.append("wide_spread")

    penalty = clamp(penalty, 0, 85)
    market_quality = clamp(resolution_quality - (penalty * 0.6))
    return {
        "resolution_quality_score": round(resolution_quality, 2),
        "event_risk_penalty": round(penalty, 2),
        "market_quality_score": round(market_quality, 2),
        "scoring_notes": ";".join(notes) if notes else "none",
    }

def market_cluster_key(title, slug):
    text = f"{title} {slug}".lower()
    if "before gta vi" in text or "before grand theft auto" in text:
        return "relative_event_chain_before_gta_vi"
    if "2026 fifa world cup" in text and "win" in text:
        return "2026_fifa_world_cup_winner"
    if "2026 nba finals" in text and "win" in text:
        return "2026_nba_finals_winner"
    if "2026 nhl stanley cup" in text and "win" in text:
        return "2026_nhl_stanley_cup_winner"
    if "2028 democratic presidential nomination" in text:
        return "2028_democratic_nomination"
    if "harvey weinstein" in text and "sentenced" in text:
        return "harvey_weinstein_sentencing"
    if "airdrop" in text:
        return "crypto_airdrop"
    normalized = re.sub(r"[^a-z0-9]+", "_", (slug or title).lower()).strip("_")
    return normalized[:80] or "uncategorized"

def cluster_penalty_for_rank(rank):
    if rank <= 1:
        return 0
    if rank == 2:
        return 8
    if rank == 3:
        return 14
    if rank == 4:
        return 20
    if rank == 5:
        return 26
    return 34

def apply_cluster_adjustments(rows):
    cluster_counts = {}
    for row in sorted(rows, key=lambda item: item["base_opportunity_score"], reverse=True):
        key = row["cluster_key"]
        cluster_counts[key] = cluster_counts.get(key, 0) + 1
        rank = cluster_counts[key]
        penalty = cluster_penalty_for_rank(rank)
        row["cluster_rank"] = rank
        row["cluster_penalty"] = penalty
        row["opportunity_score"] = round(clamp(row["base_opportunity_score"] - penalty), 2)
        row["scanner_label"] = label_for_score(row["opportunity_score"])
        if penalty:
            notes = [] if row["scoring_notes"] == "none" else row["scoring_notes"].split(";")
            notes.append(f"cluster_rank_{rank}")
            row["scoring_notes"] = ";".join(notes)
    return rows

def score_market(market):
    title = market.get("question") or market.get("title") or "UNKNOWN_MARKET"
    slug = str(market.get("slug") or "")
    price = extract_price(market)

    volume = safe_float(market.get("volumeClob"), safe_float(market.get("volume"), 0)) or 0
    volume_24hr = safe_float(market.get("volume24hrClob"), safe_float(market.get("volume24hr"), 0)) or 0
    volume_1wk = safe_float(market.get("volume1wkClob"), safe_float(market.get("volume1wk"), 0)) or 0
    liquidity = safe_float(market.get("liquidity"), 0) or 0
    liquidity_clob = safe_float(market.get("liquidityClob"), liquidity) or 0
    open_interest = safe_float(market.get("openInterest"), 0) or 0
    best_bid = safe_float(market.get("bestBid"))
    best_ask = safe_float(market.get("bestAsk"))
    spread = extract_spread(market)

    if price is None:
        return None

    activity_score = max(log_score(volume_24hr, 5), log_score(volume_1wk, 6) * 0.8)
    liquidity_score = max(log_score(liquidity, 6), log_score(liquidity_clob, 6))
    open_interest_score = log_score(open_interest, 6)
    spread_score = spread_quality_score(spread)
    accepting_orders = market.get("acceptingOrders")
    if accepting_orders is None:
        order_acceptance_score = 45
    else:
        order_acceptance_score = 100 if safe_bool(accepting_orders) else 0
    enable_order_book = market.get("enableOrderBook")
    price_score = price_zone_score(price)
    orderbook_score = 100 if safe_bool(enable_order_book) else 35
    competitive_score = clamp((safe_float(market.get("competitive"), 0.5) or 0.5) * 100)
    movement_penalty = price_move_penalty(market)
    quality = quality_profile(market, title, liquidity_clob or liquidity, volume_24hr, spread)

    # Review-only ranking, not a trade signal. This prioritizes markets that are
    # liquid, active, mechanically clear, and worth human research time.
    raw_score = (
        activity_score * 0.25
        + liquidity_score * 0.16
        + open_interest_score * 0.08
        + spread_score * 0.13
        + quality["resolution_quality_score"] * 0.15
        + price_score * 0.09
        + orderbook_score * 0.07
        + order_acceptance_score * 0.04
        + competitive_score * 0.03
        - quality["event_risk_penalty"]
        - movement_penalty
    )
    base_opportunity_score = round(clamp(raw_score), 2)

    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "market": title,
        "platform": "Polymarket",
        "current_price": price,
        "implied_probability": round(price * 100, 2),
        "volume": volume,
        "volume_24hr": volume_24hr,
        "volume_1wk": volume_1wk,
        "liquidity": liquidity,
        "liquidity_clob": liquidity_clob,
        "open_interest": open_interest,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": round(spread, 6) if spread is not None else None,
        "activity_score": round(activity_score, 2),
        "liquidity_score": round(liquidity_score, 2),
        "open_interest_score": round(open_interest_score, 2),
        "spread_score": spread_score,
        "order_acceptance_score": order_acceptance_score,
        "resolution_quality_score": quality["resolution_quality_score"],
        "price_zone_score": price_score,
        "market_quality_score": quality["market_quality_score"],
        "event_risk_penalty": quality["event_risk_penalty"],
        "price_move_penalty": movement_penalty,
        "base_opportunity_score": base_opportunity_score,
        "cluster_key": market_cluster_key(title, slug),
        "cluster_rank": 1,
        "cluster_penalty": 0,
        "opportunity_score": base_opportunity_score,
        "scanner_label": label_for_score(base_opportunity_score),
        "scoring_notes": quality["scoring_notes"],
        "market_id": market.get("id"),
        "slug": slug,
        "end_date": market.get("endDate"),
        "enable_order_book": None if enable_order_book is None else safe_bool(enable_order_book),
        "accepting_orders": None if accepting_orders is None else safe_bool(accepting_orders),
        "one_day_price_change": safe_float(market.get("oneDayPriceChange")),
        "one_week_price_change": safe_float(market.get("oneWeekPriceChange")),
    }

def main():
    markets = fetch_markets(limit=100)
    rows = []

    for market in markets:
        scored = score_market(market)
        if scored:
            rows.append(scored)

    apply_cluster_adjustments(rows)
    rows.sort(key=lambda r: r["opportunity_score"], reverse=True)

    csv_path = OUT_DIR / "polymarket_opportunities.csv"
    json_path = OUT_DIR / "polymarket_opportunities.json"

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    json_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    print(f"Scanned markets: {len(markets)}")
    print(f"Scored markets: {len(rows)}")
    print()
    print("Top opportunities:")
    for r in rows[:10]:
        print(
            f'{r["opportunity_score"]:>6} | {r["current_price"]:<5} | '
            f'{r["scanner_label"]:<13} | base={r["base_opportunity_score"]:<5} '
            f'cluster={r["cluster_rank"]:<2} | {r["market"][:80]}'
        )

    print()
    print(f"Saved: {csv_path}")
    print(f"Saved: {json_path}")

if __name__ == "__main__":
    main()

import importlib.util
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "scan_polymarket.py"
SPEC = importlib.util.spec_from_file_location("scan_polymarket", SCRIPT_PATH)
scan_polymarket = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scan_polymarket)


class PolymarketScannerScoringTests(unittest.TestCase):
    def clear_market(self):
        return {
            "id": "world-cup-france",
            "question": "Will France win the 2026 FIFA World Cup?",
            "slug": "will-france-win-2026-fifa-world-cup",
            "description": (
                "This market resolves Yes if France wins the 2026 FIFA World Cup final. "
                "The resolution source is the official FIFA match result."
            ),
            "outcomePrices": '["0.16", "0.84"]',
            "volume": "48612259.86",
            "volumeClob": "48612259.86",
            "volume24hr": "50000",
            "volume24hrClob": "50000",
            "volume1wk": "750000",
            "volume1wkClob": "750000",
            "liquidity": "6012361.98",
            "liquidityClob": "6012361.98",
            "openInterest": "1000000",
            "bestBid": "0.15",
            "bestAsk": "0.16",
            "spread": "0.01",
            "competitive": "0.95",
            "enableOrderBook": True,
            "acceptingOrders": True,
            "active": True,
            "closed": False,
            "endDate": "2026-07-20T00:00:00Z",
            "oneDayPriceChange": "0.01",
            "oneWeekPriceChange": "0.03",
        }

    def novelty_market(self):
        return {
            "id": "jesus-before-gta",
            "question": "Will Jesus Christ return before GTA VI?",
            "slug": "will-jesus-christ-return-before-gta-vi",
            "description": (
                "This market resolves based on whether Jesus Christ returns before GTA VI. "
                "If neither occurs by the deadline, this market resolves to 50-50."
            ),
            "outcomePrices": '["0.49", "0.51"]',
            "volume": "11568557.84",
            "volumeClob": "11568557.84",
            "volume24hr": "90000",
            "volume24hrClob": "90000",
            "volume1wk": "600000",
            "volume1wkClob": "600000",
            "liquidity": "476025.52",
            "liquidityClob": "476025.52",
            "openInterest": "400000",
            "bestBid": "0.48",
            "bestAsk": "0.50",
            "spread": "0.02",
            "competitive": "0.95",
            "enableOrderBook": True,
            "acceptingOrders": True,
            "active": True,
            "closed": False,
            "endDate": "2026-07-31T12:00:00Z",
            "oneDayPriceChange": "0.01",
            "oneWeekPriceChange": "0.02",
        }

    def test_quality_penalties_reduce_chained_novelty_markets(self):
        clear = scan_polymarket.score_market(self.clear_market())
        novelty = scan_polymarket.score_market(self.novelty_market())

        self.assertGreater(clear["opportunity_score"], novelty["opportunity_score"])
        self.assertEqual(clear["scanner_label"], "REVIEW_HIGH")
        self.assertLess(novelty["opportunity_score"], 55)
        self.assertIn("relative_event_chain", novelty["scoring_notes"])
        self.assertIn("fallback_50_50_resolution", novelty["scoring_notes"])
        self.assertIn("supernatural_or_unverifiable_language", novelty["scoring_notes"])

    def test_thin_unclear_markets_stay_low_priority(self):
        market = self.clear_market()
        market.update(
            {
                "question": "Will vague rumor happen?",
                "description": "Rumor market.",
                "volume24hr": "1",
                "volume24hrClob": "1",
                "volume1wk": "10",
                "volume1wkClob": "10",
                "liquidity": "50",
                "liquidityClob": "50",
                "enableOrderBook": False,
                "acceptingOrders": False,
                "bestBid": "0.40",
                "bestAsk": "0.64",
                "spread": "0.24",
                "outcomePrices": '["0.52", "0.48"]',
            }
        )
        scored = scan_polymarket.score_market(market)

        self.assertEqual(scored["scanner_label"], "LOW_PRIORITY")
        self.assertIn("thin_liquidity", scored["scoring_notes"])
        self.assertIn("low_recent_volume", scored["scoring_notes"])
        self.assertIn("not_accepting_orders", scored["scoring_notes"])
        self.assertIn("wide_spread", scored["scoring_notes"])

    def test_market_structure_penalties_reduce_wide_inactive_markets(self):
        healthy = scan_polymarket.score_market(self.clear_market())
        stale = self.clear_market()
        stale.update(
            {
                "acceptingOrders": False,
                "bestBid": "0.08",
                "bestAsk": "0.22",
                "spread": "0.14",
                "oneDayPriceChange": "0.22",
                "oneWeekPriceChange": "0.31",
            }
        )
        scored = scan_polymarket.score_market(stale)

        self.assertLess(scored["opportunity_score"], healthy["opportunity_score"])
        self.assertLess(scored["spread_score"], healthy["spread_score"])
        self.assertGreater(scored["price_move_penalty"], 0)
        self.assertIn("not_accepting_orders", scored["scoring_notes"])
        self.assertIn("wide_spread", scored["scoring_notes"])

    def test_cluster_adjustment_diversifies_event_families(self):
        markets = []
        for team in ["Spain", "France", "Portugal", "England"]:
            market = self.clear_market()
            market["question"] = f"Will {team} win the 2026 FIFA World Cup?"
            market["slug"] = f"will-{team.lower()}-win-2026-fifa-world-cup"
            markets.append(scan_polymarket.score_market(market))
        nba = self.clear_market()
        nba["question"] = "Will the New York Knicks win the 2026 NBA Finals?"
        nba["slug"] = "will-the-new-york-knicks-win-the-2026-nba-finals"
        markets.append(scan_polymarket.score_market(nba))

        scan_polymarket.apply_cluster_adjustments(markets)
        world_cup = [row for row in markets if row["cluster_key"] == "2026_fifa_world_cup_winner"]
        knicks = next(row for row in markets if row["cluster_key"] == "2026_nba_finals_winner")

        self.assertEqual([row["cluster_rank"] for row in world_cup], [1, 2, 3, 4])
        self.assertEqual([row["cluster_penalty"] for row in world_cup], [0, 8, 14, 20])
        self.assertEqual(knicks["cluster_penalty"], 0)
        self.assertLess(world_cup[-1]["opportunity_score"], world_cup[-1]["base_opportunity_score"])


if __name__ == "__main__":
    unittest.main()

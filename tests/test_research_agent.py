import json
import tempfile
import unittest
from pathlib import Path

from quant_desk_module.research_agent import (
    QuantDeskAgent,
    calculate_expected_value,
    calculate_kelly_fraction,
    classify_recommendation,
    parse_resolution_criteria,
)


class QuantDeskResearchAgentTests(unittest.TestCase):
    def sample_payload(self):
        return {
            "market": "Will Event X happen by Dec 31, 2026?",
            "platform": "Polymarket",
            "side": "YES",
            "current_market_price": 0.42,
            "bid": 0.41,
            "ask": 0.43,
            "liquidity": "moderate depth",
            "time_horizon": "6 months",
            "resolution_criteria": "Resolves YES if the official Polymarket resolution source confirms Event X by Dec 31, 2026.",
            "fair_probability_low": 0.48,
            "fair_probability_base": 0.55,
            "fair_probability_high": 0.61,
            "bankroll": 1000,
            "risk_controls": {
                "max_kelly_fraction": 0.03,
                "daily_realized_pnl": 0,
                "max_daily_loss": 100,
            },
            "evidence_sources": [
                {
                    "source": "Official schedule",
                    "strength": "PRIMARY",
                    "timestamp": "2026-06-11T12:00:00Z",
                    "notes": "Primary source confirms relevant timing.",
                }
            ],
            "dry_run": True,
        }

    def test_ev_and_recommendation_thresholds(self):
        self.assertAlmostEqual(calculate_expected_value(0.55, 0.42), 0.13)
        self.assertEqual(classify_recommendation(0.13), "MODERATE_BUY_SELECTED_SIDE")
        self.assertEqual(classify_recommendation(-0.16), "STRONG_FADE_SELECTED_SIDE")

    def test_kelly_is_capped(self):
        kelly = calculate_kelly_fraction(0.65, 0.40, max_fraction=0.05)
        self.assertAlmostEqual(kelly["raw_fraction"], 0.416667)
        self.assertEqual(kelly["cap_fraction"], 0.05)
        self.assertEqual(kelly["capped_fraction"], 0.05)

    def test_resolution_parser_flags_sources_and_dates(self):
        parsed = parse_resolution_criteria(
            "Resolves from the official Kalshi rules if the government release confirms it by Dec 31, 2026."
        )
        self.assertEqual(parsed["status"], "parsed")
        self.assertIn("Dec 31, 2026", parsed["detected_dates"])
        self.assertIn("official_source", parsed["settlement_sources"])
        self.assertEqual(parsed["risk_level"], "LOW")

    def test_analysis_tracks_dry_run_evidence_and_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = QuantDeskAgent(data_dir=Path(tmp))
            result = agent.analyze(self.sample_payload())

            self.assertFalse(result["live_trading_allowed"])
            self.assertEqual(result["recommendation"], "MODERATE_BUY_SELECTED_SIDE")
            self.assertEqual(result["authority_status"], "NEEDS_HUMAN_APPROVAL")
            self.assertEqual(result["final_decision"], "HUMAN_APPROVAL_REQUIRED")
            self.assertIn("rule_ambiguity_score", result)
            self.assertIn("execution_risk_score", result)
            self.assertTrue(result["readiness_gates"]["evidence_sources_are_logged"])
            self.assertTrue(result["readiness_gates"]["dry_run_results_are_tracked"])
            self.assertTrue(result["readiness_gates"]["every_action_writes_a_receipt"])

            receipts = (Path(tmp) / "receipts.jsonl").read_text(encoding="utf-8").strip().splitlines()
            dry_runs = (Path(tmp) / "dry_runs.jsonl").read_text(encoding="utf-8").strip().splitlines()
            evidence = (Path(tmp) / "evidence_sources.jsonl").read_text(encoding="utf-8").strip().splitlines()

            self.assertGreaterEqual(len(receipts), 3)
            self.assertEqual(len(dry_runs), 1)
            self.assertEqual(len(evidence), 1)
            self.assertIn("action_receipt_hash", result)

            receipt = json.loads(receipts[-1])
            self.assertEqual(receipt["action"], "research_score")
            self.assertEqual(receipt["status"], "completed")

    def test_loss_limit_blocks_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = self.sample_payload()
            payload["risk_controls"]["daily_realized_pnl"] = -101
            result = QuantDeskAgent(data_dir=Path(tmp)).analyze(payload)
            self.assertEqual(result["recommendation"], "NO_TRADE")
            self.assertEqual(result["position_size"], "NONE")
            self.assertIn("daily_loss_limit_reached", result["key_risks"])

    def test_live_trade_request_is_blocked_and_receipted(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = QuantDeskAgent(data_dir=Path(tmp)).request_live_trade(self.sample_payload())
            self.assertEqual(result["status"], "BLOCKED")
            self.assertFalse(result["live_trading_allowed"])
            receipts = (Path(tmp) / "receipts.jsonl").read_text(encoding="utf-8")
            self.assertIn("live_trade_request_blocked", receipts)


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import unittest
from pathlib import Path

from quant_desk_module.audit import audit_analysis
from quant_desk_module.calibration import CALIBRATION_FIELDS, grade_analysis_outcome, summarize_calibration
from quant_desk_module.queue import build_review_queue
from quant_desk_module.receipts import verify_receipt_chain
from quant_desk_module.validator import validate_analysis
from quant_desk_module.research_agent import (
    DECISION_RECEIPT_FIELDS,
    QuantDeskAgent,
    ReceiptLedger,
    calculate_expected_value,
    calculate_kelly_fraction,
    classify_recommendation,
    is_execution_request,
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
            self.assertEqual(result["parallel_limit"], 5)
            self.assertEqual(result["execution_lane_count"], 5)
            self.assertEqual(len(result["execution_lanes"]), 5)
            self.assertEqual(
                [lane["name"] for lane in result["execution_lanes"]],
                [
                    "MARKET_STRUCTURE_REPORT",
                    "INTELLIGENCE_REPORT",
                    "PROBABILITY_EDGE_REPORT",
                    "RISK_PORTFOLIO_REPORT",
                    "AUTHORITY_RECEIPT_CALIBRATION_REPORT",
                ],
            )
            self.assertEqual(result["risk_portfolio_report"]["full_kelly"], result["kelly"]["full_kelly"])
            self.assertEqual(result["risk_portfolio_report"]["fractional_kelly"], result["kelly"]["fractional_kelly"])
            self.assertEqual(result["authority_receipt_report"]["governance_status"], "REVIEW_REQUIRED")
            self.assertEqual(result["calibration_tracking"]["status"], "pending_resolution")
            self.assertTrue(result["readiness_gates"]["evidence_sources_are_logged"])
            self.assertTrue(result["readiness_gates"]["dry_run_results_are_tracked"])
            self.assertTrue(result["readiness_gates"]["five_execution_lanes_are_generated"])
            self.assertTrue(result["readiness_gates"]["advanced_governance_reports_are_generated"])
            self.assertTrue(result["readiness_gates"]["every_action_writes_a_receipt"])

            receipts = (Path(tmp) / "receipts.jsonl").read_text(encoding="utf-8").strip().splitlines()
            decision_receipts = (Path(tmp) / "receipts" / "decision_receipts.csv").read_text(
                encoding="utf-8"
            )
            dry_runs = (Path(tmp) / "dry_runs.jsonl").read_text(encoding="utf-8").strip().splitlines()
            evidence = (Path(tmp) / "evidence_sources.jsonl").read_text(encoding="utf-8").strip().splitlines()

            self.assertGreaterEqual(len(receipts), 3)
            self.assertIn(result["action_receipt_hash"], decision_receipts)
            self.assertEqual(len(dry_runs), 1)
            self.assertEqual(len(evidence), 1)
            self.assertIn("action_receipt_hash", result)
            self.assertTrue(validate_analysis(result)["ok"])

            receipt = json.loads(receipts[-1])
            self.assertEqual(receipt["action"], "research_score")
            self.assertEqual(receipt["status"], "completed")

    def test_weak_evidence_blocks_positive_sizing(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = self.sample_payload()
            payload["evidence_sources"] = [
                {
                    "source": "Unverified social post",
                    "strength": "WEAK",
                    "notes": "Rumor only.",
                }
            ]
            result = QuantDeskAgent(data_dir=Path(tmp)).analyze(payload)
            self.assertEqual(result["recommendation"], "NO_TRADE")
            self.assertEqual(result["position_size"], "NONE")
            self.assertEqual(result["authority_status"], "BLOCKED")
            self.assertEqual(result["final_decision"], "WATCHLIST")
            self.assertIn("weak_or_missing_evidence", result["hard_rule_failures"])
            self.assertEqual(result["governance_report"]["status"], "WATCHLIST")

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

    def test_execution_requested_through_analysis_is_blocked(self):
        self.assertTrue(is_execution_request("place_live_order"))
        self.assertFalse(is_execution_request("research_score"))
        with tempfile.TemporaryDirectory() as tmp:
            payload = self.sample_payload()
            payload["requested_action"] = "execute_live_trade"
            result = QuantDeskAgent(data_dir=Path(tmp)).analyze(payload)
            self.assertEqual(result["status"], "BLOCKED")
            self.assertFalse(result["live_trading_allowed"])
            self.assertIn("broker_execution_surface_absent", result["live_trading_blockers"])

    def test_receipt_chain_verifier_accepts_and_rejects(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "receipts.jsonl"
            ledger = ReceiptLedger(path)
            ledger.write_receipt("one", "ok", {"a": 1}, {"b": 2})
            ledger.write_receipt("two", "ok", {"c": 3}, {"d": 4})
            self.assertTrue(verify_receipt_chain(path)["ok"])

            lines = path.read_text(encoding="utf-8").splitlines()
            tampered = json.loads(lines[0])
            tampered["status"] = "tampered"
            lines[0] = json.dumps(tampered, sort_keys=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            result = verify_receipt_chain(path)
            self.assertFalse(result["ok"])
            self.assertTrue(any(item["error"] == "receipt_hash mismatch" for item in result["failures"]))

    def test_outcome_grading_updates_calibration_and_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            analysis = QuantDeskAgent(data_dir=data_dir).analyze(self.sample_payload())
            result = grade_analysis_outcome(analysis, outcome=1, lesson="won as expected", data_dir=data_dir)
            self.assertTrue(result["ok"])
            self.assertEqual(result["outcome"]["outcome"], 1)
            self.assertAlmostEqual(result["calibration"]["brier_score"], 0.2025)
            self.assertAlmostEqual(result["calibration"]["market_baseline_brier_score"], 0.3364)
            self.assertAlmostEqual(result["calibration"]["brier_skill_vs_market"], 0.398038)
            self.assertEqual(result["calibration"]["probability_bucket"], "0.50-0.60")
            self.assertEqual(result["source_reliability"]["updated_count"], 1)
            calibration_summary = summarize_calibration(data_dir / "calibration" / "calibration.csv")
            self.assertEqual(calibration_summary["count"], 1)
            self.assertAlmostEqual(calibration_summary["average_brier_skill_vs_market"], 0.398038)
            self.assertEqual(calibration_summary["bucket_summary"][0]["probability_bucket"], "0.50-0.60")
            self.assertAlmostEqual(calibration_summary["bucket_summary"][0]["observed_rate"], 1.0)
            reliability_csv = (data_dir / "reliability" / "source_reliability.csv").read_text(encoding="utf-8")
            self.assertIn("Official schedule", reliability_csv)
            self.assertIn("100.0", reliability_csv)
            self.assertTrue(verify_receipt_chain(data_dir / "receipts.jsonl")["ok"])

    def test_calibration_csv_header_is_repaired_for_new_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            calibration_path = data_dir / "calibration" / "calibration.csv"
            calibration_path.parent.mkdir(parents=True, exist_ok=True)
            calibration_path.write_text(
                "market,predicted_probability,outcome,brier_score,log_loss,calibration_error\n",
                encoding="utf-8",
            )

            analysis = QuantDeskAgent(data_dir=data_dir).analyze(self.sample_payload())
            grade_analysis_outcome(analysis, outcome=1, data_dir=data_dir)

            header = calibration_path.read_text(encoding="utf-8").splitlines()[0].split(",")
            self.assertEqual(header, CALIBRATION_FIELDS)
            summary = summarize_calibration(calibration_path)
            self.assertEqual(summary["count"], 1)
            self.assertIn("average_market_baseline_brier_score", summary)

    def test_review_queue_is_review_only_and_receipted(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            scan_path = data_dir / "scan.json"
            queue_path = data_dir / "opportunities" / "queue.csv"
            scan_path.write_text(
                json.dumps(
                    [
                        {"market": "A", "platform": "LOCAL", "current_price": 0.42, "liquidity": 1000, "opportunity_score": 72},
                        {"market": "B", "platform": "LOCAL", "current_price": 0.12, "liquidity": 10, "opportunity_score": 20},
                    ]
                ),
                encoding="utf-8",
            )
            result = build_review_queue(scan_path, queue_path, data_dir=data_dir, minimum_score=55)
            self.assertTrue(result["ok"])
            self.assertFalse(result["live_trading_allowed"])
            self.assertEqual(result["queued_count"], 1)
            queue_text = queue_path.read_text(encoding="utf-8")
            self.assertIn("REVIEW_ONLY", queue_text)
            self.assertIn("market_quality_score", queue_text)
            self.assertIn("cluster_penalty", queue_text)
            self.assertIn("spread_score", queue_text)
            self.assertIn("accepting_orders", queue_text)
            self.assertTrue(verify_receipt_chain(data_dir / "receipts.jsonl")["ok"])

    def test_analysis_validator_flags_execution_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            analysis = QuantDeskAgent(data_dir=Path(tmp)).analyze(self.sample_payload())
            self.assertTrue(validate_analysis(analysis)["ok"])
            analysis["live_trading_allowed"] = True
            result = validate_analysis(analysis)
            self.assertFalse(result["ok"])
            self.assertIn("live_trading_allowed must be false", result["errors"])

    def test_analysis_validator_enforces_v4_lanes(self):
        with tempfile.TemporaryDirectory() as tmp:
            analysis = QuantDeskAgent(data_dir=Path(tmp)).analyze(self.sample_payload())
            analysis["execution_lanes"][0]["name"] = "OLD_MARKET_PARSE_REPORT"
            result = validate_analysis(analysis)
            self.assertFalse(result["ok"])
            self.assertIn("execution_lanes do not match the v4 lane contract", result["errors"])

    def test_analysis_audit_links_artifact_to_research_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            analysis = QuantDeskAgent(data_dir=data_dir).analyze(self.sample_payload())
            analysis_path = data_dir / "analysis.json"
            analysis_path.write_text(json.dumps(analysis, sort_keys=True), encoding="utf-8")

            result = audit_analysis(analysis_path, data_dir / "receipts.jsonl")
            self.assertTrue(result["ok"])
            self.assertTrue(result["receipt_found"])
            self.assertTrue(result["receipt_output_hash_matches"])
            self.assertEqual(result["receipt_action"], "research_score")

            analysis["edge"] = 0.99
            analysis_path.write_text(json.dumps(analysis, sort_keys=True), encoding="utf-8")
            tampered = audit_analysis(analysis_path, data_dir / "receipts.jsonl")
            self.assertFalse(tampered["ok"])
            self.assertIn("analysis output_hash does not match research receipt", tampered["errors"])

    def test_analysis_audit_requires_all_action_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            analysis = QuantDeskAgent(data_dir=data_dir).analyze(self.sample_payload())
            analysis["action_receipts"][0]["receipt_hash"] = "missing-action-receipt"
            analysis_path = data_dir / "analysis.json"
            analysis_path.write_text(json.dumps(analysis, sort_keys=True), encoding="utf-8")

            result = audit_analysis(analysis_path, data_dir / "receipts.jsonl")
            self.assertFalse(result["ok"])
            self.assertIn("action receipt not found in ledger: evidence_sources_logged", result["errors"])

    def test_decision_receipt_csv_header_is_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            decision_path = data_dir / "receipts" / "decision_receipts.csv"
            decision_path.parent.mkdir(parents=True, exist_ok=True)
            decision_path.write_text(
                "receipt_id,timestamp,market,side,price,fair_probability,edge,ev,"
                "risk_score,authority_status,decision\n"
                "old,2026-01-01T00:00:00Z,Old,YES,0.4,0.5,0.1,0.1,20,"
                "NEEDS_HUMAN_APPROVAL,HUMAN_APPROVAL_REQUIRED,oldhash\n",
                encoding="utf-8",
            )

            analysis = QuantDeskAgent(data_dir=data_dir).analyze(self.sample_payload())
            header = decision_path.read_text(encoding="utf-8").splitlines()[0].split(",")
            self.assertEqual(header, DECISION_RECEIPT_FIELDS)

            analysis_path = data_dir / "analysis.json"
            analysis_path.write_text(json.dumps(analysis, sort_keys=True), encoding="utf-8")
            self.assertTrue(audit_analysis(analysis_path, data_dir / "receipts.jsonl")["ok"])


if __name__ == "__main__":
    unittest.main()

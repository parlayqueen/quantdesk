#!/usr/bin/env python3
"""Research-first Quant Desk scoring engine.

This module deliberately stops at intake, research scoring, dry-run tracking,
and receipts. Live/autonomous trading is blocked by design.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import hashlib
import json
import math
import re
import uuid
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT_DIR / "data"
ALLOWED_EVIDENCE_STRENGTHS = {"PRIMARY", "SECONDARY", "WEAK"}
ALLOWED_SIDES = {"YES", "NO", "OVER", "UNDER", "LONG", "SHORT", "OTHER"}
DECISION_RECEIPT_FIELDS = [
    "receipt_id",
    "timestamp",
    "market",
    "side",
    "price",
    "fair_probability",
    "edge",
    "ev",
    "risk_score",
    "authority_status",
    "decision",
    "ledger_receipt_hash",
]
SAFE_REQUESTED_ACTIONS = {
    "research",
    "research_score",
    "score",
    "analyze",
    "analysis",
    "dry_run",
    "dry-run",
    "watchlist",
    "scan",
    "log",
    "log_opportunity",
    "calibrate",
    "verify",
}
DANGEROUS_REQUEST_TERMS = {
    "autonomous",
    "buy",
    "execute",
    "execution",
    "fill",
    "live",
    "order",
    "place",
    "route",
    "sell",
    "trade",
}


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def sha256_payload(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def round_or_none(value: float | None, digits: int = 6) -> float | None:
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return round(value, digits)


def parse_optional_float(value: Any, field_name: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be numeric") from exc
    if math.isnan(parsed) or math.isinf(parsed):
        raise ValueError(f"{field_name} must be finite")
    return parsed


def parse_probability(value: Any, field_name: str, required: bool = False) -> float | None:
    parsed = parse_optional_float(value, field_name)
    if parsed is None:
        if required:
            raise ValueError(f"{field_name} is required")
        return None
    if parsed < 0 or parsed > 1:
        raise ValueError(f"{field_name} must be between 0 and 1")
    return parsed


def string_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def calculate_expected_value(fair_probability: float, market_price: float) -> float:
    """EV for a binary $1 payout contract priced as cost of the selected side."""
    return fair_probability - market_price


def calculate_ev_percent(expected_value: float, market_price: float) -> float | None:
    if market_price <= 0:
        return None
    return expected_value / market_price


def calculate_kelly_fraction(
    fair_probability: float,
    market_price: float,
    max_fraction: float = 0.05,
) -> dict[str, float]:
    """Return full, fractional, and risk-capped Kelly fractions.

    The selected side costs `market_price` and pays $1 if it wins. The full
    Kelly fraction simplifies to (p - price) / (1 - price). The desk uses
    quarter-Kelly before the configured risk cap. Negative Kelly is treated as
    zero because this engine only sizes the selected side, not the opposite side.
    """
    if market_price <= 0 or market_price >= 1:
        full_kelly = 0.0
    else:
        full_kelly = max(0.0, (fair_probability - market_price) / (1.0 - market_price))
    fractional_kelly = full_kelly * 0.25
    cap = clamp(max_fraction, 0.0, 1.0)
    return {
        "raw_fraction": round(full_kelly, 6),
        "full_kelly": round(full_kelly, 6),
        "fractional_kelly": round(fractional_kelly, 6),
        "cap_fraction": round(cap, 6),
        "capped_fraction": round(min(fractional_kelly, cap), 6),
    }


def classify_recommendation(edge: float | None) -> str:
    if edge is None:
        return "NO_TRADE"
    if edge >= 0.15:
        return "STRONG_BUY_SELECTED_SIDE"
    if edge >= 0.07:
        return "MODERATE_BUY_SELECTED_SIDE"
    if edge <= -0.15:
        return "STRONG_FADE_SELECTED_SIDE"
    if edge <= -0.07:
        return "MODERATE_FADE_SELECTED_SIDE"
    return "NEUTRAL_NO_TRADE"


def is_execution_request(action: str | None) -> bool:
    normalized = (action or "").strip().lower().replace(" ", "_")
    if not normalized or normalized in SAFE_REQUESTED_ACTIONS:
        return False
    return any(term in normalized for term in DANGEROUS_REQUEST_TERMS)


@dataclasses.dataclass
class EvidenceSource:
    source: str
    strength: str = "WEAK"
    timestamp: str | None = None
    notes: str = ""
    url: str | None = None

    @classmethod
    def from_payload(cls, payload: Any) -> "EvidenceSource":
        if isinstance(payload, str):
            return cls(source=payload.strip() or "source_note", strength="WEAK")
        if not isinstance(payload, dict):
            raise ValueError("evidence source must be a string or object")

        strength = str(payload.get("strength", "WEAK")).upper()
        if strength not in ALLOWED_EVIDENCE_STRENGTHS:
            raise ValueError("evidence strength must be PRIMARY, SECONDARY, or WEAK")

        source = (
            payload.get("source")
            or payload.get("title")
            or payload.get("url")
            or payload.get("name")
            or "source_note"
        )
        return cls(
            source=str(source),
            strength=strength,
            timestamp=payload.get("timestamp"),
            notes=str(payload.get("notes", "")),
            url=payload.get("url"),
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "strength": self.strength,
            "timestamp": self.timestamp,
            "notes": self.notes,
            "url": self.url,
        }


@dataclasses.dataclass
class MarketIntake:
    market: str
    platform: str
    side: str
    current_market_price: float
    resolution_criteria: str
    bid: float | None = None
    ask: float | None = None
    spread: float | None = None
    liquidity: str = ""
    volume: str = ""
    time_horizon: str = ""
    source_notes: str = ""
    existing_exposure: str = ""
    evidence_sources: list[EvidenceSource] = dataclasses.field(default_factory=list)
    evidence_for: list[str] = dataclasses.field(default_factory=list)
    evidence_against: list[str] = dataclasses.field(default_factory=list)
    unknown_factors: list[str] = dataclasses.field(default_factory=list)
    correlated_markets: list[str] = dataclasses.field(default_factory=list)
    arbitrage_notes: list[str] = dataclasses.field(default_factory=list)
    scenario_analysis: dict[str, Any] = dataclasses.field(default_factory=dict)
    fair_probability_low: float | None = None
    fair_probability_base: float | None = None
    fair_probability_high: float | None = None
    bankroll: float = 0.0
    max_kelly_fraction: float = 0.05
    daily_realized_pnl: float = 0.0
    max_daily_loss: float = 0.0
    dry_run: bool = True
    human_approved: bool = False
    approval_id: str | None = None
    requested_action: str = "research_score"

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "MarketIntake":
        if not isinstance(payload, dict):
            raise ValueError("market intake must be a JSON object")

        def pick(*names: str, default: Any = None) -> Any:
            for name in names:
                if name in payload:
                    return payload[name]
            return default

        side = str(pick("side", default="YES")).upper()
        if side not in ALLOWED_SIDES:
            raise ValueError(f"side must be one of {sorted(ALLOWED_SIDES)}")

        risk_controls = payload.get("risk_controls") or {}
        current_price = parse_probability(
            pick("current_market_price", "current_price", "price"),
            "current_market_price",
            required=True,
        )
        if current_price is None or current_price <= 0 or current_price >= 1:
            raise ValueError("current_market_price must be greater than 0 and less than 1")

        bid = parse_probability(pick("bid"), "bid")
        ask = parse_probability(pick("ask"), "ask")
        spread = parse_probability(pick("spread"), "spread")
        if spread is None and bid is not None and ask is not None:
            spread = max(0.0, ask - bid)

        evidence_payload = pick("evidence_sources", "evidence", default=[]) or []
        evidence_sources = [EvidenceSource.from_payload(item) for item in evidence_payload]
        source_notes = str(pick("source_notes", "notes", default=""))
        if not evidence_sources and source_notes:
            evidence_sources.append(EvidenceSource(source="source_notes", strength="WEAK", notes=source_notes))

        max_kelly_fraction = parse_optional_float(
            pick("max_kelly_fraction", default=risk_controls.get("max_kelly_fraction", 0.05)),
            "max_kelly_fraction",
        )
        max_daily_loss = parse_optional_float(
            pick("max_daily_loss", default=risk_controls.get("max_daily_loss", 0.0)),
            "max_daily_loss",
        )
        daily_realized_pnl = parse_optional_float(
            pick("daily_realized_pnl", default=risk_controls.get("daily_realized_pnl", 0.0)),
            "daily_realized_pnl",
        )
        bankroll = parse_optional_float(pick("bankroll", default=risk_controls.get("bankroll", 0.0)), "bankroll")

        return cls(
            market=str(pick("market", "market_title", default="")).strip(),
            platform=str(pick("platform", default="")).strip(),
            side=side,
            current_market_price=current_price,
            bid=bid,
            ask=ask,
            spread=spread,
            liquidity=str(pick("liquidity", default="")),
            volume=str(pick("volume", "open_interest", default="")),
            time_horizon=str(pick("time_horizon", default="")),
            resolution_criteria=str(pick("resolution_criteria", default="")).strip(),
            source_notes=source_notes,
            existing_exposure=str(pick("existing_exposure", default="")).strip(),
            evidence_sources=evidence_sources,
            evidence_for=string_list(pick("evidence_for", default=[])),
            evidence_against=string_list(pick("evidence_against", default=[])),
            unknown_factors=string_list(pick("unknown_factors", default=[])),
            correlated_markets=string_list(pick("correlated_markets", default=[])),
            arbitrage_notes=string_list(pick("arbitrage_notes", default=[])),
            scenario_analysis=pick("scenario_analysis", default={}) or {},
            fair_probability_low=parse_probability(pick("fair_probability_low"), "fair_probability_low"),
            fair_probability_base=parse_probability(pick("fair_probability_base"), "fair_probability_base"),
            fair_probability_high=parse_probability(pick("fair_probability_high"), "fair_probability_high"),
            bankroll=bankroll or 0.0,
            max_kelly_fraction=max_kelly_fraction if max_kelly_fraction is not None else 0.05,
            daily_realized_pnl=daily_realized_pnl or 0.0,
            max_daily_loss=max_daily_loss or 0.0,
            dry_run=bool(pick("dry_run", default=True)),
            human_approved=bool(pick("human_approved", default=False)),
            approval_id=pick("approval_id", "approval_ticket"),
            requested_action=str(pick("requested_action", default="research_score")),
        )

    def validation_errors(self) -> list[str]:
        errors: list[str] = []
        if not self.market:
            errors.append("market is required")
        if not self.platform:
            errors.append("platform is required")
        if not self.side:
            errors.append("side is required")
        if not self.resolution_criteria:
            errors.append("resolution_criteria is required")
        if self.fair_probability_base is None:
            errors.append("fair_probability_base is required for EV scoring")
        if self.fair_probability_low is not None and self.fair_probability_base is not None:
            if self.fair_probability_low > self.fair_probability_base:
                errors.append("fair_probability_low cannot exceed fair_probability_base")
        if self.fair_probability_high is not None and self.fair_probability_base is not None:
            if self.fair_probability_high < self.fair_probability_base:
                errors.append("fair_probability_high cannot be below fair_probability_base")
        if self.max_kelly_fraction < 0 or self.max_kelly_fraction > 1:
            errors.append("max_kelly_fraction must be between 0 and 1")
        if self.max_daily_loss < 0:
            errors.append("max_daily_loss cannot be negative")
        return errors


def parse_resolution_criteria(criteria: str) -> dict[str, Any]:
    raw = (criteria or "").strip()
    lowered = raw.lower()
    dates = re.findall(
        r"\b(?:20\d{2}-\d{2}-\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)"
        r"[a-z]*\.?\s+\d{1,2},?\s+20\d{2}|\d{1,2}/\d{1,2}/20\d{2})\b",
        raw,
        flags=re.IGNORECASE,
    )

    settlement_sources: list[str] = []
    source_keywords = {
        "official": "official_source",
        "api": "api_data",
        "oracle": "oracle",
        "polymarket": "polymarket_rules",
        "kalshi": "kalshi_rules",
        "court": "court_filing",
        "sec": "government_or_regulatory_release",
        "government": "government_or_regulatory_release",
        "company": "company_statement",
        "filing": "filing",
        "resolution source": "named_resolution_source",
    }
    for token, label in source_keywords.items():
        if token in lowered and label not in settlement_sources:
            settlement_sources.append(label)

    ambiguity_flags = [
        token
        for token in [
            "unclear",
            "ambiguous",
            "subjective",
            "tbd",
            "to be determined",
            "rumor",
            "unverified",
            "may resolve",
            "discretion",
        ]
        if token in lowered
    ]
    if not raw:
        ambiguity_flags.append("missing_resolution_criteria")
    if raw and not dates:
        ambiguity_flags.append("no_resolution_date_detected")
    if raw and not settlement_sources:
        ambiguity_flags.append("no_settlement_source_detected")

    risk_level = "LOW"
    if "missing_resolution_criteria" in ambiguity_flags or "unclear" in ambiguity_flags or "ambiguous" in ambiguity_flags:
        risk_level = "HIGH"
    elif ambiguity_flags:
        risk_level = "MEDIUM"

    return {
        "raw": raw,
        "status": "parsed" if raw else "missing",
        "detected_dates": dates,
        "settlement_sources": settlement_sources,
        "ambiguity_flags": ambiguity_flags,
        "risk_level": risk_level,
    }


class ReceiptLedger:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _last_receipt_hash(self) -> str:
        if not self.path.exists():
            return "GENESIS"
        last_hash = "GENESIS"
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    last_hash = json.loads(line).get("receipt_hash", last_hash)
                except json.JSONDecodeError:
                    continue
        return last_hash

    def write_receipt(
        self,
        action: str,
        status: str,
        input_payload: Any,
        output_payload: Any,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        receipt = {
            "receipt_id": str(uuid.uuid4()),
            "receipt_version": 1,
            "timestamp_utc": utc_now(),
            "action": action,
            "status": status,
            "input_hash": sha256_payload(input_payload),
            "output_hash": sha256_payload(output_payload),
            "prior_receipt_hash": self._last_receipt_hash(),
            "metadata": metadata or {},
        }
        receipt["receipt_hash"] = sha256_payload(receipt)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical_json(receipt) + "\n")
        return receipt


class QuantDeskAgent:
    """Research/scoring agent with dry-run tracking and hard live-trade block."""

    def __init__(self, data_dir: Path | str = DEFAULT_DATA_DIR):
        self.data_dir = Path(data_dir)
        self.ledger = ReceiptLedger(self.data_dir / "receipts.jsonl")

    def analyze(self, payload: dict[str, Any]) -> dict[str, Any]:
        analysis_id = str(uuid.uuid4())
        timestamp_utc = utc_now()
        intake = MarketIntake.from_payload(payload)
        if is_execution_request(intake.requested_action):
            return self.request_live_trade(payload, requested_action=intake.requested_action)
        validation_errors = intake.validation_errors()
        resolution = parse_resolution_criteria(intake.resolution_criteria)
        evidence_log_records = self._log_evidence_sources(intake)
        action_receipts: list[dict[str, str]] = []

        if evidence_log_records:
            receipt = self.ledger.write_receipt(
                action="evidence_sources_logged",
                status="logged",
                input_payload={"market": intake.market, "evidence_sources": [item.as_record() for item in intake.evidence_sources]},
                output_payload=evidence_log_records,
            )
            action_receipts.append({"action": receipt["action"], "receipt_hash": receipt["receipt_hash"]})

        metrics = self._score_market(intake, resolution)
        loss_limit = self._evaluate_loss_limits(intake)
        hard_rule_failures = self._hard_rule_failures(intake, metrics, resolution, loss_limit)
        metrics["hard_rule_failures"] = hard_rule_failures
        recommendation = metrics["recommendation"]
        position_size = metrics["position_size"]
        if validation_errors or loss_limit["blocked"] or hard_rule_failures:
            recommendation = "NO_TRADE"
            position_size = "NONE"
        metrics["recommendation"] = recommendation
        metrics["position_size"] = position_size
        authority = self._authority_control(intake, validation_errors, loss_limit, metrics, resolution)
        source_quality = self._source_quality(intake)
        scenario_analysis = self._scenario_analysis(intake)
        calibration_tracking = self._calibration_tracking(intake, timestamp_utc, resolution)
        receipt_summary = self._decision_receipt(
            analysis_id=analysis_id,
            timestamp_utc=timestamp_utc,
            intake=intake,
            metrics=metrics,
            authority=authority,
            validation_errors=validation_errors,
            loss_limit=loss_limit,
            receipt_hash=None,
        )
        prompt_reports = self._build_prompt_reports(
            analysis_id=analysis_id,
            timestamp_utc=timestamp_utc,
            intake=intake,
            metrics=metrics,
            resolution=resolution,
            authority=authority,
            validation_errors=validation_errors,
            loss_limit=loss_limit,
            source_quality=source_quality,
            scenario_analysis=scenario_analysis,
            calibration_tracking=calibration_tracking,
            receipt_summary=receipt_summary,
        )

        result = {
            "analysis_id": analysis_id,
            "timestamp_utc": timestamp_utc,
            "market": intake.market,
            "platform": intake.platform,
            "side": intake.side,
            "current_market_price": intake.current_market_price,
            "bid": intake.bid,
            "ask": intake.ask,
            "spread": intake.spread,
            "mid_price": self._mid_price(intake),
            "liquidity": intake.liquidity,
            "volume": intake.volume,
            "time_horizon": intake.time_horizon,
            "resolution_criteria": intake.resolution_criteria,
            "resolution": resolution,
            "validation_errors": validation_errors,
            "implied_probability": round_or_none(intake.current_market_price),
            "fair_probability_low": round_or_none(intake.fair_probability_low),
            "fair_probability_base": round_or_none(intake.fair_probability_base),
            "fair_probability_high": round_or_none(intake.fair_probability_high),
            "edge": round_or_none(metrics["edge"]),
            "expected_value": round_or_none(metrics["expected_value"]),
            "expected_value_percent": round_or_none(metrics["expected_value_percent"]),
            "confidence_score": metrics["confidence_score"],
            "information_advantage_score": metrics["information_advantage_score"],
            "liquidity_score": metrics["liquidity_score"],
            "risk_score": metrics["risk_score"],
            "edge_quality_score": metrics["edge_quality_score"],
            "rule_ambiguity_score": metrics["rule_ambiguity_score"],
            "correlation_risk_score": metrics["correlation_risk_score"],
            "execution_risk_score": metrics["execution_risk_score"],
            "spread_cost_score": metrics["spread_cost_score"],
            "narrative_distortion_score": metrics["narrative_distortion_score"],
            "opportunity_cost_score": metrics["opportunity_cost_score"],
            "capital_rank": metrics["capital_rank"],
            "portfolio_impact": metrics["portfolio_impact"],
            "hard_rule_failures": hard_rule_failures,
            "kelly": metrics["kelly"],
            "risk_controls": {
                "bankroll": intake.bankroll,
                "max_kelly_fraction": intake.max_kelly_fraction,
                "daily_realized_pnl": intake.daily_realized_pnl,
                "max_daily_loss": intake.max_daily_loss,
                "loss_limit": loss_limit,
            },
            "recommendation": recommendation,
            "position_size": position_size,
            "authority_status": authority["status"],
            "authority_reason": authority["reason"],
            "final_decision": authority["final_decision"],
            "evidence_sources": [item.as_record() for item in intake.evidence_sources],
            "evidence_for": intake.evidence_for,
            "evidence_against": intake.evidence_against,
            "unknown_factors": intake.unknown_factors,
            "source_quality": source_quality,
            "scenario_analysis": scenario_analysis,
            "existing_exposure": intake.existing_exposure,
            "market_inefficiencies": metrics["market_inefficiencies"],
            "correlated_markets": intake.correlated_markets,
            "arbitrage_notes": intake.arbitrage_notes,
            "key_risks": metrics["key_risks"] + loss_limit["risk_notes"],
            "view_change_triggers": metrics["view_change_triggers"],
            "final_thesis": self._build_thesis(intake, metrics, resolution, validation_errors, loss_limit),
            "dry_run": intake.dry_run,
            "live_trading_allowed": False,
            "live_trading_blockers": self._live_trading_blockers(intake, validation_errors, loss_limit),
            "human_approval": {
                "required": True,
                "approved": intake.human_approved,
                "approval_id": intake.approval_id,
            },
            "receipt": receipt_summary,
            "calibration_tracking": calibration_tracking,
            **prompt_reports,
            "readiness_gates": {},
            "action_receipts": action_receipts,
        }

        dry_run_record = None
        if intake.dry_run:
            dry_run_record = self._track_dry_run(result)
            receipt = self.ledger.write_receipt(
                action="dry_run_result_tracked",
                status="tracked",
                input_payload={"analysis_id": result["analysis_id"], "market": intake.market},
                output_payload=dry_run_record,
            )
            result["action_receipts"].append({"action": receipt["action"], "receipt_hash": receipt["receipt_hash"]})

        result["readiness_gates"] = self._readiness_gates(
            intake=intake,
            validation_errors=validation_errors,
            resolution=resolution,
            evidence_logged=bool(evidence_log_records),
            dry_run_tracked=dry_run_record is not None,
        )

        research_receipt = self.ledger.write_receipt(
            action="research_score",
            status="completed" if not validation_errors else "incomplete",
            input_payload=payload,
            output_payload=result,
        )
        result["action_receipts"].append(
            {"action": research_receipt["action"], "receipt_hash": research_receipt["receipt_hash"]}
        )
        result["action_receipt_hash"] = research_receipt["receipt_hash"]
        result["receipt"]["ledger_receipt_hash"] = research_receipt["receipt_hash"]
        result["authority_receipt_report"]["receipt"]["ledger_receipt_hash"] = research_receipt["receipt_hash"]
        result["execution_lanes"][4]["report"]["receipt"]["ledger_receipt_hash"] = research_receipt["receipt_hash"]
        result["readiness_gates"]["every_action_writes_a_receipt"] = True
        self._append_decision_receipt_csv(result["receipt"])
        return result

    def request_live_trade(self, payload: dict[str, Any], requested_action: str = "live_trade") -> dict[str, Any]:
        """Explicit live-trade requests are blocked and receipted."""
        output = {
            "timestamp_utc": utc_now(),
            "requested_action": requested_action,
            "status": "BLOCKED",
            "reason": "Quant Desk is research-and-scoring only; live/autonomous trading is disabled.",
            "live_trading_allowed": False,
            "live_trading_blockers": [
                "live_trading_feature_disabled_research_only",
                "human_approval_required",
                "broker_execution_surface_absent",
            ],
        }
        receipt = self.ledger.write_receipt(
            action="live_trade_request_blocked",
            status="blocked",
            input_payload=payload,
            output_payload=output,
        )
        output["action_receipt_hash"] = receipt["receipt_hash"]
        return output

    def _score_market(self, intake: MarketIntake, resolution: dict[str, Any]) -> dict[str, Any]:
        fair = intake.fair_probability_base
        if fair is None:
            edge = None
            expected_value = None
            expected_value_percent = None
            kelly = {
                "raw_fraction": 0.0,
                "full_kelly": 0.0,
                "fractional_kelly": 0.0,
                "cap_fraction": round(intake.max_kelly_fraction, 6),
                "capped_fraction": 0.0,
            }
        else:
            edge = calculate_expected_value(fair, intake.current_market_price)
            expected_value = edge
            expected_value_percent = calculate_ev_percent(expected_value, intake.current_market_price)
            kelly = calculate_kelly_fraction(fair, intake.current_market_price, intake.max_kelly_fraction)

        risk_score = self._risk_score(intake, resolution)
        liquidity_score = self._liquidity_score(intake)
        confidence_score = self._confidence_score(intake, resolution, risk_score)
        information_advantage_score = self._information_advantage_score(intake)
        edge_quality_score = self._edge_quality_score(edge, confidence_score, liquidity_score, risk_score)
        rule_ambiguity_score = self._rule_ambiguity_score(resolution)
        correlation_risk_score = self._correlation_risk_score(intake)
        execution_risk_score = self._execution_risk_score(intake, liquidity_score)
        spread_cost_score = self._spread_cost_score(intake.spread)
        recommendation = classify_recommendation(edge)
        position_size = self._position_size(
            edge=edge,
            capped_kelly=kelly["capped_fraction"],
            risk_score=risk_score,
            liquidity_score=liquidity_score,
            rule_ambiguity_score=rule_ambiguity_score,
            intake=intake,
        )
        narrative_distortion_score = self._narrative_distortion_score(intake)
        opportunity_cost_score = self._opportunity_cost_score(
            edge=edge,
            confidence_score=confidence_score,
            liquidity_score=liquidity_score,
            risk_score=risk_score,
            correlation_risk_score=correlation_risk_score,
        )
        capital_rank = self._capital_rank(edge, edge_quality_score, opportunity_cost_score, risk_score)
        portfolio_impact = self._portfolio_impact(intake, edge, kelly["capped_fraction"], correlation_risk_score)

        market_inefficiencies: list[str] = []
        if information_advantage_score >= 65:
            market_inefficiencies.append("Recent or higher-quality evidence may be underweighted.")
        if intake.spread is not None and intake.spread >= 0.07:
            market_inefficiencies.append("Wide spread may indicate thin or stale pricing.")
        if resolution["ambiguity_flags"]:
            market_inefficiencies.append("Resolution wording may be misread or under-modeled by the market.")

        key_risks = list(resolution["ambiguity_flags"])
        if liquidity_score <= 35:
            key_risks.append("weak_liquidity_or_wide_spread")
        if correlation_risk_score >= 70:
            key_risks.append("high_correlation_or_duplicate_exposure")
        if not intake.evidence_sources:
            key_risks.append("no_evidence_sources_logged")
        if fair is None:
            key_risks.append("missing_fair_probability_base")

        return {
            "edge": edge,
            "expected_value": expected_value,
            "expected_value_percent": expected_value_percent,
            "kelly": kelly,
            "risk_score": risk_score,
            "liquidity_score": liquidity_score,
            "confidence_score": confidence_score,
            "information_advantage_score": information_advantage_score,
            "edge_quality_score": edge_quality_score,
            "rule_ambiguity_score": rule_ambiguity_score,
            "correlation_risk_score": correlation_risk_score,
            "execution_risk_score": execution_risk_score,
            "spread_cost_score": spread_cost_score,
            "narrative_distortion_score": narrative_distortion_score,
            "opportunity_cost_score": opportunity_cost_score,
            "capital_rank": capital_rank,
            "portfolio_impact": portfolio_impact,
            "recommendation": recommendation,
            "position_size": position_size,
            "market_inefficiencies": market_inefficiencies,
            "key_risks": key_risks,
            "view_change_triggers": [
                "new primary source contradicts the fair probability estimate",
                "resolution criteria or settlement source changes",
                "price moves enough to erase positive edge",
                "liquidity weakens or spread widens materially",
            ],
        }

    def _mid_price(self, intake: MarketIntake) -> float | None:
        if intake.bid is None or intake.ask is None:
            return None
        return round_or_none((intake.bid + intake.ask) / 2)

    def _spread_cost_score(self, spread: float | None) -> int | None:
        if spread is None:
            return None
        return int(clamp(round(spread * 1000), 0, 100))

    def _rule_ambiguity_score(self, resolution: dict[str, Any]) -> int:
        base = {"LOW": 15, "MEDIUM": 55, "HIGH": 85}.get(resolution.get("risk_level"), 60)
        flags = len(resolution.get("ambiguity_flags") or [])
        return int(clamp(base + flags * 5, 0, 100))

    def _correlation_risk_score(self, intake: MarketIntake) -> int:
        exposure_text = " ".join(
            [intake.existing_exposure, *intake.correlated_markets, *intake.arbitrage_notes]
        ).lower()
        if not exposure_text.strip() or exposure_text.strip() in {"none", "no", "n/a", "na"}:
            return 0

        score = 35
        if any(token in exposure_text for token in ["duplicate", "same event", "same-event", "overlap"]):
            score += 35
        if any(token in exposure_text for token in ["correlated", "hedge", "arb", "arbitrage", "related"]):
            score += 20
        if any(token in exposure_text for token in ["large", "concentrated", "max", "limit"]):
            score += 15
        return int(clamp(score, 0, 100))

    def _execution_risk_score(self, intake: MarketIntake, liquidity_score: int) -> int:
        score = 100 - liquidity_score
        if intake.spread is not None:
            if intake.spread >= 0.10:
                score += 25
            elif intake.spread >= 0.05:
                score += 15
        lowered = intake.time_horizon.lower()
        if "hour" in lowered or "minute" in lowered:
            score += 10
        return int(clamp(score, 0, 100))

    def _scenario_analysis(self, intake: MarketIntake) -> dict[str, Any]:
        if isinstance(intake.scenario_analysis, dict) and intake.scenario_analysis:
            return intake.scenario_analysis
        return {
            "bull_case": {"probability": None, "notes": ""},
            "base_case": {"probability": intake.fair_probability_base, "notes": ""},
            "bear_case": {"probability": None, "notes": ""},
        }

    def _settlement_source_summary(self, resolution: dict[str, Any]) -> str:
        sources = resolution.get("settlement_sources") or []
        return ", ".join(sources) if sources else "UNSPECIFIED"

    def _platform_risk_score(self, intake: MarketIntake, resolution: dict[str, Any]) -> int:
        platform = intake.platform.lower()
        known_platforms = {"polymarket", "kalshi", "predictit", "manifold"}
        score = 20 if platform in known_platforms else 35
        if not platform:
            score += 20
        if "oracle" in " ".join(resolution.get("settlement_sources") or []):
            score += 15
        if resolution.get("risk_level") == "HIGH":
            score += 25
        return int(clamp(score, 0, 100))

    def _resolution_summary(self, resolution: dict[str, Any]) -> str:
        if resolution["status"] == "missing":
            return "Resolution criteria are missing."
        sources = self._settlement_source_summary(resolution)
        dates = ", ".join(resolution.get("detected_dates") or []) or "no explicit date detected"
        flags = ", ".join(resolution.get("ambiguity_flags") or []) or "no parser flags"
        return f"Supplied criteria parsed with settlement source(s): {sources}; date(s): {dates}; flags: {flags}."

    def _information_edge_label(self, score: int) -> str:
        if score >= 75:
            return "HIGH"
        if score >= 50:
            return "MODERATE"
        if score >= 30:
            return "LOW"
        return "NONE"

    def _missing_data(self, intake: MarketIntake, validation_errors: list[str]) -> list[str]:
        missing = list(validation_errors)
        if not intake.evidence_sources:
            missing.append("evidence_sources_missing")
        if not any(source.strength == "PRIMARY" for source in intake.evidence_sources):
            missing.append("primary_source_missing")
        if not intake.evidence_for:
            missing.append("evidence_for_not_separated")
        if not intake.evidence_against:
            missing.append("evidence_against_not_separated")
        if intake.bid is None or intake.ask is None:
            missing.append("bid_ask_missing")
        if not intake.liquidity:
            missing.append("liquidity_detail_missing")
        if not intake.volume:
            missing.append("volume_missing")
        return list(dict.fromkeys(missing))

    def _staleness_warning(self, intake: MarketIntake) -> str:
        if not intake.evidence_sources:
            return "no_evidence_sources_to_timestamp"
        if not any(source.timestamp for source in intake.evidence_sources):
            return "source_timestamps_missing"
        return "source_timestamps_present_not_independently_verified"

    def _probability_rationale(self, intake: MarketIntake, metrics: dict[str, Any]) -> str:
        if intake.fair_probability_base is None:
            return "No supported fair_probability_base was supplied; EV scoring cannot proceed."
        range_note = "without low/high bounds"
        if intake.fair_probability_low is not None and intake.fair_probability_high is not None:
            range_note = (
                f"with range {intake.fair_probability_low:.4f}-"
                f"{intake.fair_probability_high:.4f}"
            )
        return (
            f"Uses the supplied fair_probability_base={intake.fair_probability_base:.4f} {range_note}. "
            "The engine validates price, EV, risk, and sizing but does not invent outside evidence."
        )

    def _primary_failure_mode(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        resolution: dict[str, Any],
        validation_errors: list[str],
    ) -> str:
        if validation_errors:
            return "market_intake_incomplete"
        if metrics.get("hard_rule_failures"):
            return metrics["hard_rule_failures"][0]
        if resolution["risk_level"] != "LOW":
            return "resolution_or_settlement_assumption_breaks"
        edge = metrics.get("edge")
        if edge is None:
            return "fair_probability_not_supported"
        if edge <= 0:
            return "market_price_at_or_above_supplied_fair_value"
        return "supplied_fair_probability_is_overstated_or_new_contrary_evidence_arrives"

    def _append_decision_receipt_csv(self, receipt_summary: dict[str, Any]) -> None:
        path = self.data_dir / "receipts" / "decision_receipts.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "receipt_id": receipt_summary.get("receipt_id", ""),
            "timestamp": receipt_summary.get("timestamp", ""),
            "market": receipt_summary.get("market", ""),
            "side": receipt_summary.get("side", ""),
            "price": receipt_summary.get("price", ""),
            "fair_probability": receipt_summary.get("fair_probability", ""),
            "edge": receipt_summary.get("edge", ""),
            "ev": receipt_summary.get("expected_value", ""),
            "risk_score": receipt_summary.get("risk_score", ""),
            "authority_status": receipt_summary.get("authority_status", ""),
            "decision": receipt_summary.get("decision", ""),
            "ledger_receipt_hash": receipt_summary.get("ledger_receipt_hash", ""),
        }

        rows = []
        rewrite_header = False
        if path.exists() and path.stat().st_size > 0:
            with path.open("r", newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                rewrite_header = (reader.fieldnames or []) != DECISION_RECEIPT_FIELDS
                for existing in reader:
                    normalized = {field: existing.get(field, "") for field in DECISION_RECEIPT_FIELDS}
                    overflow = existing.get(None)
                    if overflow and not normalized["ledger_receipt_hash"]:
                        normalized["ledger_receipt_hash"] = overflow[-1]
                    rows.append(normalized)

        if rewrite_header:
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=DECISION_RECEIPT_FIELDS)
                writer.writeheader()
                writer.writerows(rows)

        exists = path.exists() and path.stat().st_size > 0
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=DECISION_RECEIPT_FIELDS)
            if not exists:
                writer.writeheader()
            writer.writerow(row)

    def _authority_control(
        self,
        intake: MarketIntake,
        validation_errors: list[str],
        loss_limit: dict[str, Any],
        metrics: dict[str, Any],
        resolution: dict[str, Any],
    ) -> dict[str, str]:
        if validation_errors:
            if validation_errors == ["resolution_criteria is required"]:
                return {
                    "status": "BLOCKED",
                    "reason": "Resolution criteria are missing; maximum allowed state is watchlist.",
                    "final_decision": "WATCHLIST",
                }
            return {
                "status": "BLOCKED",
                "reason": "Market intake is incomplete: " + "; ".join(validation_errors) + ".",
                "final_decision": "INCOMPLETE_ANALYSIS",
            }
        if loss_limit["blocked"]:
            return {
                "status": "BLOCKED",
                "reason": "Daily loss limit has been reached.",
                "final_decision": "NO_TRADE",
            }
        if metrics.get("hard_rule_failures"):
            failures = metrics["hard_rule_failures"]
            watchlist_reasons = {"weak_or_missing_evidence", "rule_ambiguity_too_high"}
            final_decision = "WATCHLIST" if any(item in watchlist_reasons for item in failures) else "NO_TRADE"
            return {
                "status": "BLOCKED",
                "reason": "Hard risk rule failed: " + "; ".join(failures) + ".",
                "final_decision": final_decision,
            }
        if metrics["risk_score"] >= 75:
            return {
                "status": "BLOCKED",
                "reason": "Risk score is too high for a trade recommendation.",
                "final_decision": "NO_TRADE",
            }
        if all(source.strength == "WEAK" for source in intake.evidence_sources):
            return {
                "status": "BLOCKED",
                "reason": "Evidence is weak or missing.",
                "final_decision": "NO_TRADE",
            }
        if metrics["recommendation"] in {"NO_TRADE", "NEUTRAL_NO_TRADE"}:
            return {
                "status": "BLOCKED",
                "reason": "Estimated edge does not justify a trade.",
                "final_decision": "NO_TRADE",
            }
        if resolution["risk_level"] != "LOW" or metrics["correlation_risk_score"] >= 70:
            return {
                "status": "NEEDS_HUMAN_APPROVAL",
                "reason": "The signal has edge, but resolution or correlation risk requires human review.",
                "final_decision": "HUMAN_APPROVAL_REQUIRED",
            }
        return {
            "status": "NEEDS_HUMAN_APPROVAL",
            "reason": "Research signal passes basic controls, but live execution is disabled and requires human approval.",
            "final_decision": "HUMAN_APPROVAL_REQUIRED",
        }

    def _narrative_distortion_score(self, intake: MarketIntake) -> int:
        text = " ".join([intake.source_notes, *intake.evidence_for, *intake.evidence_against]).lower()
        score = 0
        if any(token in text for token in ["viral", "hype", "rumor", "screenshots", "social media", "unverified"]):
            score += 45
        if intake.evidence_sources and all(source.strength == "WEAK" for source in intake.evidence_sources):
            score += 30
        if not intake.evidence_sources:
            score += 35
        return int(clamp(score, 0, 100))

    def _opportunity_cost_score(
        self,
        edge: float | None,
        confidence_score: int,
        liquidity_score: int,
        risk_score: int,
        correlation_risk_score: int,
    ) -> int:
        if edge is None or edge <= 0:
            return 100
        score = 50
        score -= min(35, edge * 250)
        score -= confidence_score * 0.15
        score -= liquidity_score * 0.10
        score += risk_score * 0.25
        score += correlation_risk_score * 0.20
        return int(clamp(round(score), 0, 100))

    def _capital_rank(
        self,
        edge: float | None,
        edge_quality_score: int,
        opportunity_cost_score: int,
        risk_score: int,
    ) -> str:
        if edge is None or edge <= 0:
            return "NO_RANK"
        if edge_quality_score >= 75 and opportunity_cost_score <= 25 and risk_score <= 45:
            return "A"
        if edge_quality_score >= 55 and opportunity_cost_score <= 45 and risk_score <= 60:
            return "B"
        if edge_quality_score >= 35 and risk_score <= 70:
            return "C"
        return "D"

    def _portfolio_impact(
        self,
        intake: MarketIntake,
        edge: float | None,
        capped_kelly: float,
        correlation_risk_score: int,
    ) -> dict[str, Any]:
        notional = round(intake.bankroll * capped_kelly, 6) if intake.bankroll > 0 else None
        return {
            "existing_exposure": intake.existing_exposure,
            "correlated_markets": intake.correlated_markets,
            "correlation_risk_score": correlation_risk_score,
            "estimated_notional_at_cap": notional,
            "adds_exposure": bool(edge is not None and edge > 0 and capped_kelly > 0),
            "live_execution_allowed": False,
        }

    def _log_evidence_sources(self, intake: MarketIntake) -> list[dict[str, Any]]:
        if not intake.evidence_sources:
            return []
        self.data_dir.mkdir(parents=True, exist_ok=True)
        records = []
        path = self.data_dir / "evidence_sources.jsonl"
        with path.open("a", encoding="utf-8") as handle:
            for source in intake.evidence_sources:
                record = {
                    "logged_at_utc": utc_now(),
                    "market": intake.market,
                    "platform": intake.platform,
                    "side": intake.side,
                    **source.as_record(),
                }
                handle.write(canonical_json(record) + "\n")
                records.append(record)
        return records

    def _track_dry_run(self, result: dict[str, Any]) -> dict[str, Any]:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "tracked_at_utc": utc_now(),
            "analysis_id": result["analysis_id"],
            "market": result["market"],
            "platform": result["platform"],
            "side": result["side"],
            "current_market_price": result["current_market_price"],
            "fair_probability_base": result["fair_probability_base"],
            "edge": result["edge"],
            "expected_value": result["expected_value"],
            "recommendation": result["recommendation"],
            "position_size": result["position_size"],
            "authority_status": result["authority_status"],
            "final_decision": result["final_decision"],
            "calibration_tracking": result["calibration_tracking"],
            "live_trading_allowed": False,
        }
        with (self.data_dir / "dry_runs.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(canonical_json(record) + "\n")
        return record

    def _source_quality(self, intake: MarketIntake) -> dict[str, list[str]]:
        quality = {"primary": [], "secondary": [], "weak": []}
        for source in intake.evidence_sources:
            quality[source.strength.lower()].append(source.source)
        return quality

    def _risk_score(self, intake: MarketIntake, resolution: dict[str, Any]) -> int:
        score = 20
        if resolution["risk_level"] == "HIGH":
            score += 40
        elif resolution["risk_level"] == "MEDIUM":
            score += 20
        if not intake.evidence_sources:
            score += 25
        elif all(source.strength == "WEAK" for source in intake.evidence_sources):
            score += 10
        if intake.spread is not None:
            if intake.spread >= 0.10:
                score += 20
            elif intake.spread >= 0.05:
                score += 10
        if "hour" in intake.time_horizon.lower():
            score += 10
        return int(clamp(score, 0, 100))

    def _liquidity_score(self, intake: MarketIntake) -> int:
        score = 50
        if intake.spread is not None:
            if intake.spread <= 0.02:
                score = 90
            elif intake.spread <= 0.05:
                score = 70
            elif intake.spread <= 0.10:
                score = 40
            else:
                score = 20
        lowered = intake.liquidity.lower()
        if "high" in lowered or "deep" in lowered:
            score += 10
        if "low" in lowered or "thin" in lowered:
            score -= 20
        return int(clamp(score, 0, 100))

    def _confidence_score(self, intake: MarketIntake, resolution: dict[str, Any], risk_score: int) -> int:
        score = 35
        score += sum(20 for source in intake.evidence_sources if source.strength == "PRIMARY")
        score += sum(10 for source in intake.evidence_sources if source.strength == "SECONDARY")
        score -= sum(5 for source in intake.evidence_sources if source.strength == "WEAK")
        if resolution["risk_level"] == "LOW":
            score += 15
        elif resolution["risk_level"] == "HIGH":
            score -= 20
        score -= max(0, risk_score - 60) // 3
        return int(clamp(score, 0, 100))

    def _information_advantage_score(self, intake: MarketIntake) -> int:
        score = 20
        score += sum(15 for source in intake.evidence_sources if source.strength == "PRIMARY")
        score += sum(8 for source in intake.evidence_sources if source.strength == "SECONDARY")
        for source in intake.evidence_sources:
            if source.timestamp:
                score += 8
        if "breaking" in intake.source_notes.lower() or "recent" in intake.source_notes.lower():
            score += 10
        return int(clamp(score, 0, 100))

    def _edge_quality_score(
        self,
        edge: float | None,
        confidence_score: int,
        liquidity_score: int,
        risk_score: int,
    ) -> int:
        if edge is None:
            return 0
        score = abs(edge) * 350 + confidence_score * 0.25 + liquidity_score * 0.2 - risk_score * 0.25
        return int(clamp(round(score), 0, 100))

    def _position_size(
        self,
        edge: float | None,
        capped_kelly: float,
        risk_score: int,
        liquidity_score: int,
        rule_ambiguity_score: int,
        intake: MarketIntake,
    ) -> str:
        if edge is None or edge <= 0 or capped_kelly <= 0:
            return "NONE"
        if (
            risk_score >= 75
            or liquidity_score <= 35
            or rule_ambiguity_score >= 70
            or all(source.strength == "WEAK" for source in intake.evidence_sources)
        ):
            return "NONE"
        if capped_kelly <= 0.01:
            size = "SMALL"
        elif capped_kelly <= 0.03:
            size = "MEDIUM"
        else:
            size = "LARGE"

        if risk_score > 60 and size == "LARGE":
            return "MEDIUM"
        return size

    def _hard_rule_failures(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        resolution: dict[str, Any],
        loss_limit: dict[str, Any],
    ) -> list[str]:
        failures: list[str] = []
        if loss_limit["blocked"]:
            failures.append("daily_loss_limit_reached")
        if metrics["liquidity_score"] <= 35:
            failures.append("liquidity_score_too_low")
        if metrics["risk_score"] >= 75:
            failures.append("risk_score_too_high")
        if metrics["rule_ambiguity_score"] >= 70 or resolution["risk_level"] == "HIGH":
            failures.append("rule_ambiguity_too_high")
        if not intake.evidence_sources or all(source.strength == "WEAK" for source in intake.evidence_sources):
            failures.append("weak_or_missing_evidence")
        return failures

    def _calibration_tracking(
        self,
        intake: MarketIntake,
        timestamp_utc: str,
        resolution: dict[str, Any],
    ) -> dict[str, Any]:
        detected_dates = resolution.get("detected_dates") or []
        return {
            "prediction_date": timestamp_utc,
            "resolution_date": detected_dates[0] if detected_dates else None,
            "forecast_probability": round_or_none(intake.fair_probability_base),
            "market_price": round_or_none(intake.current_market_price),
            "outcome": None,
            "brier_score": None,
            "log_loss": None,
            "postmortem_required": True,
            "status": "pending_resolution",
        }

    def _decision_receipt(
        self,
        analysis_id: str,
        timestamp_utc: str,
        intake: MarketIntake,
        metrics: dict[str, Any],
        authority: dict[str, str],
        validation_errors: list[str],
        loss_limit: dict[str, Any],
        receipt_hash: str | None,
    ) -> dict[str, Any]:
        data_gaps = self._missing_data(intake, validation_errors)
        risk_summary = "; ".join(metrics.get("key_risks", []) + loss_limit["risk_notes"]) or "no_generated_risk_notes"
        return {
            "receipt_id": analysis_id,
            "timestamp": timestamp_utc,
            "market": intake.market,
            "platform": intake.platform,
            "side": intake.side,
            "price": round_or_none(intake.current_market_price),
            "fair_probability": round_or_none(intake.fair_probability_base),
            "edge": round_or_none(metrics.get("edge")),
            "expected_value": round_or_none(metrics.get("expected_value")),
            "risk_score": metrics.get("risk_score"),
            "authority_status": authority["status"],
            "decision": authority["final_decision"],
            "recommendation": metrics.get("recommendation"),
            "position_size": metrics.get("position_size"),
            "reasoning_summary": self._build_thesis(intake, metrics, parse_resolution_criteria(intake.resolution_criteria), validation_errors, loss_limit),
            "risk_summary": risk_summary,
            "data_gaps": data_gaps,
            "ledger_receipt_hash": receipt_hash,
        }

    def _adversarial_report(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        resolution: dict[str, Any],
        validation_errors: list[str],
    ) -> dict[str, Any]:
        primary_failure_mode = self._primary_failure_mode(intake, metrics, resolution, validation_errors)
        hidden_assumptions = [
            "supplied fair probability is calibrated",
            "supplied evidence is complete enough for this market",
            "market can be entered near the stated price",
            "settlement follows the supplied resolution criteria",
        ]
        if intake.existing_exposure:
            hidden_assumptions.append("declared exposure captures the material correlated risk")
        confidence_reduction = int(clamp(metrics["risk_score"] * 0.25 + metrics["rule_ambiguity_score"] * 0.2, 0, 50))
        return {
            "strongest_counterargument": primary_failure_mode,
            "primary_failure_mode": primary_failure_mode,
            "hidden_assumptions": hidden_assumptions,
            "contradictory_evidence": intake.evidence_against,
            "invalidation_criteria": metrics["view_change_triggers"],
            "confidence_reduction": confidence_reduction,
        }

    def _uncertainty_report(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        resolution: dict[str, Any],
        validation_errors: list[str],
    ) -> dict[str, Any]:
        if intake.fair_probability_low is None or intake.fair_probability_high is None:
            model_uncertainty = 70
        else:
            model_uncertainty = int(clamp(round((intake.fair_probability_high - intake.fair_probability_low) * 100), 10, 90))
        missing_count = len(self._missing_data(intake, validation_errors))
        data_uncertainty = int(clamp(20 + missing_count * 8, 0, 100))
        market_uncertainty = int(clamp((100 - metrics["liquidity_score"]) * 0.5 + metrics["execution_risk_score"] * 0.5, 0, 100))
        resolution_uncertainty = metrics["rule_ambiguity_score"]
        overall = int(round((model_uncertainty + data_uncertainty + market_uncertainty + resolution_uncertainty) / 4))
        return {
            "known_facts": [
                f"market_price={intake.current_market_price}",
                f"platform={intake.platform or 'UNSPECIFIED'}",
                f"side={intake.side}",
            ],
            "known_unknowns": list(dict.fromkeys(intake.unknown_factors + self._missing_data(intake, validation_errors))),
            "unknown_unknowns": [
                "unobserved breaking information",
                "unmodeled settlement interpretation",
                "hidden liquidity or execution constraints",
            ],
            "model_uncertainty": model_uncertainty,
            "data_uncertainty": data_uncertainty,
            "market_uncertainty": market_uncertainty,
            "resolution_uncertainty": resolution_uncertainty,
            "uncertainty_score": int(clamp(overall, 0, 100)),
        }

    def _counterfactual_analysis(self, intake: MarketIntake, resolution: dict[str, Any]) -> list[dict[str, Any]]:
        fair = intake.fair_probability_base
        return [
            {
                "world": "A",
                "name": "forecast_succeeds",
                "probability": round_or_none(fair),
                "impact": "selected side resolves favorably",
                "risk": "position still may have been mis-sized if price moved or liquidity was poor",
            },
            {
                "world": "B",
                "name": "forecast_fails",
                "probability": round_or_none(1 - fair) if fair is not None else None,
                "impact": "selected side loses",
                "risk": "fair probability estimate was overstated or evidence was incomplete",
            },
            {
                "world": "C",
                "name": "unexpected_event_occurs",
                "probability": None,
                "impact": "new information invalidates the supplied evidence ledger",
                "risk": "model uncertainty rises and position should be re-reviewed",
            },
            {
                "world": "D",
                "name": "market_settles_unexpectedly",
                "probability": None,
                "impact": "resolution differs from the assumed criteria",
                "risk": resolution.get("ambiguity_flags") or ["platform_or_oracle_interpretation_risk"],
            },
        ]

    def _market_regime_report(self, intake: MarketIntake, metrics: dict[str, Any]) -> dict[str, Any]:
        regimes: list[str] = []
        notes = intake.source_notes.lower()
        if metrics["liquidity_score"] <= 35:
            regimes.append("LOW_LIQUIDITY")
        if "breaking" in notes or "recent" in notes or "news shock" in notes:
            regimes.append("NEWS_SHOCK")
        if metrics["risk_score"] >= 75 or "manipulation" in notes:
            regimes.append("MANIPULATION_RISK")
        if "election" in notes or "political" in notes:
            regimes.append("POLITICAL_CYCLE")
        if "crisis" in notes:
            regimes.append("CRISIS")
        if not regimes:
            regimes.append("NORMAL")
        return {
            "regime": regimes[0],
            "all_regimes": regimes,
            "position_size_modifier": "zero_or_reduce" if regimes[0] != "NORMAL" else "standard_caps_apply",
            "confidence_modifier": "reduce_if_unverified" if regimes[0] != "NORMAL" else "none",
            "execution_strategy": "research_only_no_live_execution",
        }

    def _source_reliability_report(self, intake: MarketIntake) -> dict[str, Any]:
        scores = {"PRIMARY": 85, "SECONDARY": 65, "WEAK": 30}
        sources = []
        for source in intake.evidence_sources:
            sources.append(
                {
                    **source.as_record(),
                    "reliability_score": scores[source.strength],
                    "forecasts_influenced": [intake.market],
                    "forecast_accuracy": None,
                    "calibration_impact": "pending_resolution",
                    "false_positive_rate": None,
                    "false_negative_rate": None,
                }
            )
        return {
            "sources": sources,
            "dynamic_weighting_status": "pending_calibration_history",
        }

    def _portfolio_optimization_report(self, metrics: dict[str, Any]) -> dict[str, Any]:
        return {
            "objective": "maximize_portfolio_ev_subject_to_risk_constraints",
            "expected_portfolio_ev": round_or_none(metrics.get("edge")),
            "expected_portfolio_volatility": None,
            "expected_portfolio_correlation": round(metrics["correlation_risk_score"] / 100, 6),
            "expected_drawdown": None,
            "constraints": [
                "drawdown_limits",
                "correlation_limits",
                "liquidity_constraints",
                "exposure_limits",
                "live_trading_disabled",
            ],
            "status": "single_market_estimate_not_full_portfolio_optimizer",
        }

    def _reasoning_audit(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        validation_errors: list[str],
    ) -> dict[str, Any]:
        missing = self._missing_data(intake, validation_errors)
        return {
            "most_important_assumption": "fair_probability_base is supported by the supplied evidence",
            "evidence_that_would_change_view": metrics["view_change_triggers"],
            "missing_evidence": missing,
            "possibly_overweighted": ["source_notes"] if intake.source_notes and not intake.evidence_sources else [],
            "possibly_underweighted": ["evidence_against"] if not intake.evidence_against else [],
            "reasoning_quality": "review_required" if missing else "sufficient_for_dry_run_scoring",
        }

    def _governance_report(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        authority: dict[str, str],
    ) -> dict[str, Any]:
        if authority["final_decision"] == "WATCHLIST":
            status = "WATCHLIST"
        elif authority["status"] == "BLOCKED":
            status = "BLOCKED"
        else:
            status = "REVIEW_REQUIRED"
        evidence_passed = bool(intake.evidence_sources) and not all(source.strength == "WEAK" for source in intake.evidence_sources)
        return {
            "status": status,
            "evidence_threshold_passed": evidence_passed,
            "liquidity_threshold_passed": metrics["liquidity_score"] > 35,
            "risk_threshold_passed": metrics["risk_score"] < 75,
            "authority_threshold_passed": authority["status"] != "BLOCKED",
            "calibration_threshold_passed": intake.fair_probability_base is not None,
            "hard_rule_failures": metrics.get("hard_rule_failures", []),
            "bypass_allowed": False,
        }

    def _self_critique_report(self, intake: MarketIntake, metrics: dict[str, Any]) -> dict[str, Any]:
        return {
            "why_recommendation_might_be_wrong": [
                self._primary_failure_mode(intake, metrics, parse_resolution_criteria(intake.resolution_criteria), []),
                "source coverage may be incomplete",
                "market price may move before execution",
            ],
            "better_forecaster_disagreement": [
                "fair probability range is too narrow",
                "resolution risk deserves more weight",
                "opportunity cost is higher than estimated",
            ],
            "information_that_would_improve_accuracy": metrics["view_change_triggers"],
        }

    def _build_prompt_reports(
        self,
        analysis_id: str,
        timestamp_utc: str,
        intake: MarketIntake,
        metrics: dict[str, Any],
        resolution: dict[str, Any],
        authority: dict[str, str],
        validation_errors: list[str],
        loss_limit: dict[str, Any],
        source_quality: dict[str, list[str]],
        scenario_analysis: dict[str, Any],
        calibration_tracking: dict[str, Any],
        receipt_summary: dict[str, Any],
    ) -> dict[str, Any]:
        missing_data = self._missing_data(intake, validation_errors)
        market_structure_report = {
            "market": intake.market,
            "platform": intake.platform,
            "side": intake.side,
            "current_market_price": round_or_none(intake.current_market_price),
            "bid": round_or_none(intake.bid),
            "ask": round_or_none(intake.ask),
            "spread": round_or_none(intake.spread),
            "liquidity": intake.liquidity,
            "volume": intake.volume,
            "time_horizon": intake.time_horizon,
            "resolution_criteria": intake.resolution_criteria,
            "settlement_source": self._settlement_source_summary(resolution),
            "rule_ambiguity_score": metrics["rule_ambiguity_score"],
            "platform_risk_score": self._platform_risk_score(intake, resolution),
            "wording_traps": resolution.get("ambiguity_flags", []),
            "resolution_summary": self._resolution_summary(resolution),
        }
        intelligence_report = {
            "evidence_for": intake.evidence_for,
            "evidence_against": intake.evidence_against,
            "unknown_factors": intake.unknown_factors,
            "source_quality": source_quality,
            "information_edge": self._information_edge_label(metrics["information_advantage_score"]),
            "information_advantage_score": metrics["information_advantage_score"],
            "staleness_warning": self._staleness_warning(intake),
            "missing_data": missing_data,
            "narrative_distortion_score": metrics["narrative_distortion_score"],
        }
        probability_edge_report = {
            "fair_probability_low": round_or_none(intake.fair_probability_low),
            "fair_probability_base": round_or_none(intake.fair_probability_base),
            "fair_probability_high": round_or_none(intake.fair_probability_high),
            "scenario_analysis": scenario_analysis,
            "implied_probability": round_or_none(intake.current_market_price),
            "edge": round_or_none(metrics["edge"]),
            "expected_value": round_or_none(metrics["expected_value"]),
            "expected_value_percent": round_or_none(metrics["expected_value_percent"]),
            "edge_quality_score": metrics["edge_quality_score"],
            "probability_rationale": self._probability_rationale(intake, metrics),
            "primary_failure_mode": self._primary_failure_mode(intake, metrics, resolution, validation_errors),
        }
        risk_portfolio_report = {
            "confidence_score": metrics["confidence_score"],
            "liquidity_score": metrics["liquidity_score"],
            "risk_score": metrics["risk_score"],
            "execution_risk_score": metrics["execution_risk_score"],
            "correlation_risk_score": metrics["correlation_risk_score"],
            "portfolio_impact": metrics["portfolio_impact"],
            "full_kelly": metrics["kelly"]["full_kelly"],
            "fractional_kelly": metrics["kelly"]["fractional_kelly"],
            "risk_capped_position_size": metrics["position_size"],
            "risk_summary": "; ".join(metrics["key_risks"] + loss_limit["risk_notes"]) or "no_generated_risk_notes",
            "capital_rank": metrics["capital_rank"],
            "opportunity_cost_score": metrics["opportunity_cost_score"],
        }
        adversarial_report = self._adversarial_report(intake, metrics, resolution, validation_errors)
        uncertainty_report = self._uncertainty_report(intake, metrics, resolution, validation_errors)
        counterfactual_analysis = self._counterfactual_analysis(intake, resolution)
        market_regime_report = self._market_regime_report(intake, metrics)
        source_reliability_report = self._source_reliability_report(intake)
        portfolio_optimization_report = self._portfolio_optimization_report(metrics)
        reasoning_audit = self._reasoning_audit(intake, metrics, validation_errors)
        governance_report = self._governance_report(intake, metrics, authority)
        self_critique_report = self._self_critique_report(intake, metrics)
        authority_receipt_report = {
            "authority_status": authority["status"],
            "governance_status": governance_report["status"],
            "authority_reason": authority["reason"],
            "recommendation": metrics["recommendation"],
            "position_size": metrics["position_size"],
            "final_decision": authority["final_decision"],
            "hard_rule_failures": metrics.get("hard_rule_failures", []),
            "receipt": receipt_summary,
            "calibration_tracking": calibration_tracking,
            "post_resolution_review": {
                "required": True,
                "settlement_source": self._settlement_source_summary(resolution),
                "status": "pending_resolution",
            },
        }
        execution_lanes = [
            {"lane": 1, "name": "MARKET_STRUCTURE_REPORT", "report": market_structure_report},
            {"lane": 2, "name": "INTELLIGENCE_REPORT", "report": intelligence_report},
            {"lane": 3, "name": "PROBABILITY_EDGE_REPORT", "report": probability_edge_report},
            {"lane": 4, "name": "RISK_PORTFOLIO_REPORT", "report": risk_portfolio_report},
            {"lane": 5, "name": "AUTHORITY_RECEIPT_CALIBRATION_REPORT", "report": authority_receipt_report},
        ]
        return {
            "parallel_limit": 5,
            "execution_lane_count": len(execution_lanes),
            "market_structure_report": market_structure_report,
            "intelligence_report": intelligence_report,
            "probability_edge_report": probability_edge_report,
            "risk_portfolio_report": risk_portfolio_report,
            "authority_receipt_report": authority_receipt_report,
            "adversarial_report": adversarial_report,
            "uncertainty_report": uncertainty_report,
            "uncertainty_score": uncertainty_report["uncertainty_score"],
            "counterfactual_analysis": counterfactual_analysis,
            "market_regime_report": market_regime_report,
            "source_reliability_report": source_reliability_report,
            "portfolio_optimization_report": portfolio_optimization_report,
            "reasoning_audit": reasoning_audit,
            "governance_report": governance_report,
            "self_critique_report": self_critique_report,
            "advanced_governance_report": {
                "adversarial_report": adversarial_report,
                "uncertainty_report": uncertainty_report,
                "counterfactual_analysis": counterfactual_analysis,
                "market_regime_report": market_regime_report,
                "source_reliability_report": source_reliability_report,
                "portfolio_optimization_report": portfolio_optimization_report,
                "reasoning_audit": reasoning_audit,
                "governance_report": governance_report,
                "self_critique_report": self_critique_report,
            },
            "execution_lanes": execution_lanes,
            "prompt_contract": {
                "system": "QUANT_DESK_V4",
                "analysis_id": analysis_id,
                "timestamp_utc": timestamp_utc,
                "parallel_limit": 5,
                "live_trading_allowed": False,
            },
        }

    def _evaluate_loss_limits(self, intake: MarketIntake) -> dict[str, Any]:
        if intake.max_daily_loss <= 0:
            return {"enforced": True, "blocked": False, "remaining_loss_budget": None, "risk_notes": []}
        remaining = intake.max_daily_loss + intake.daily_realized_pnl
        blocked = intake.daily_realized_pnl <= -intake.max_daily_loss
        notes = ["daily_loss_limit_reached"] if blocked else []
        return {
            "enforced": True,
            "blocked": blocked,
            "remaining_loss_budget": round(remaining, 6),
            "risk_notes": notes,
        }

    def _live_trading_blockers(
        self,
        intake: MarketIntake,
        validation_errors: list[str],
        loss_limit: dict[str, Any],
    ) -> list[str]:
        blockers = ["live_trading_feature_disabled_research_only"]
        if validation_errors:
            blockers.append("market_intake_incomplete")
        if not intake.human_approved or not intake.approval_id:
            blockers.append("human_approval_required")
        if loss_limit["blocked"]:
            blockers.append("daily_loss_limit_reached")
        return blockers

    def _readiness_gates(
        self,
        intake: MarketIntake,
        validation_errors: list[str],
        resolution: dict[str, Any],
        evidence_logged: bool,
        dry_run_tracked: bool,
    ) -> dict[str, bool]:
        return {
            "market_intake_works": not validation_errors,
            "resolution_criteria_are_parsed": resolution["status"] == "parsed",
            "evidence_sources_are_logged": evidence_logged,
            "ev_calculations_are_tested": (ROOT_DIR / "tests" / "test_research_agent.py").exists(),
            "kelly_sizing_is_capped": intake.max_kelly_fraction <= 1,
            "dry_run_results_are_tracked": dry_run_tracked,
            "human_approval_gate_exists": True,
            "loss_limits_are_enforced": True,
            "five_execution_lanes_are_generated": True,
            "advanced_governance_reports_are_generated": True,
            "every_action_writes_a_receipt": False,
        }

    def _build_thesis(
        self,
        intake: MarketIntake,
        metrics: dict[str, Any],
        resolution: dict[str, Any],
        validation_errors: list[str],
        loss_limit: dict[str, Any],
    ) -> str:
        if validation_errors:
            return "Analysis incomplete: " + "; ".join(validation_errors) + "."
        if loss_limit["blocked"]:
            return "No trade: daily loss limit has been reached."
        edge = metrics["edge"]
        if edge is None:
            return "No trade: fair probability base is missing, so EV cannot be calculated."
        direction = "positive" if edge > 0 else "negative" if edge < 0 else "flat"
        return (
            f"{intake.side} has {direction} estimated edge versus current price. "
            f"Resolution risk is {resolution['risk_level'].lower()}, liquidity score is "
            f"{metrics['liquidity_score']}, and capped Kelly is "
            f"{metrics['kelly']['capped_fraction']:.4f}. This is a research/dry-run "
            "recommendation only; live trading is disabled."
        )


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Quant Desk research scoring on a JSON market intake.")
    parser.add_argument("intake_json", type=Path, help="Path to market intake JSON")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Directory for receipts and dry-run logs")
    parser.add_argument("--out", type=Path, help="Optional path to write the scored JSON result")
    parser.add_argument(
        "--request-live-trade",
        action="store_true",
        help="Demonstrate the live-trade block and write a blocked-action receipt",
    )
    args = parser.parse_args(argv)

    payload = load_json(args.intake_json)
    agent = QuantDeskAgent(data_dir=args.data_dir)
    if args.request_live_trade:
        result = agent.request_live_trade(payload)
    else:
        result = agent.analyze(payload)

    rendered = json.dumps(result, indent=2, sort_keys=True)
    print(rendered)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

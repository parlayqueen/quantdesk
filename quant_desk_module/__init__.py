"""Quant Desk research and scoring module."""

from .research_agent import (
    QuantDeskAgent,
    calculate_expected_value,
    calculate_kelly_fraction,
    classify_recommendation,
    is_execution_request,
    parse_resolution_criteria,
)
from .receipts import verify_receipt_chain
from .reliability import update_source_reliability
from .validator import validate_analysis
from .audit import audit_analysis
from .content_api import DirectContentAPI

__all__ = [
    "QuantDeskAgent",
    "DirectContentAPI",
    "calculate_expected_value",
    "calculate_kelly_fraction",
    "classify_recommendation",
    "is_execution_request",
    "parse_resolution_criteria",
    "verify_receipt_chain",
    "update_source_reliability",
    "validate_analysis",
    "audit_analysis",
]

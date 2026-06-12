"""Quant Desk research and scoring module."""

from .research_agent import (
    QuantDeskAgent,
    calculate_expected_value,
    calculate_kelly_fraction,
    classify_recommendation,
    parse_resolution_criteria,
)

__all__ = [
    "QuantDeskAgent",
    "calculate_expected_value",
    "calculate_kelly_fraction",
    "classify_recommendation",
    "parse_resolution_criteria",
]

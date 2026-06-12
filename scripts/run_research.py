#!/usr/bin/env python3
"""CLI wrapper for the Quant Desk research/scoring engine."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_desk_module.research_agent import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())

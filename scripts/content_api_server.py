#!/usr/bin/env python3
"""Run the Quant Desk direct content API server."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_desk_module.content_server import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())

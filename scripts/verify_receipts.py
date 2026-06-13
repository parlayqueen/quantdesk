#!/usr/bin/env python3
"""Verify the Quant Desk receipt hash chain."""

from pathlib import Path
import json
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_desk_module.receipts import verify_receipt_chain  # noqa: E402
from quant_desk_module.research_agent import DEFAULT_DATA_DIR  # noqa: E402


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DATA_DIR / "receipts.jsonl"
    result = verify_receipt_chain(path)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

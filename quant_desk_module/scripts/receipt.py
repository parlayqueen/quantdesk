from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_desk_module.research_agent import DEFAULT_DATA_DIR, ReceiptLedger  # noqa: E402


receipt = ReceiptLedger(DEFAULT_DATA_DIR / "receipts.jsonl").write_receipt(
    action="manual_receipt_ping",
    status="logged",
    input_payload={"source": "quant_desk_module/scripts/receipt.py"},
    output_payload={"live_trading_allowed": False},
)

print()
print("RECEIPT HASH:", receipt["receipt_hash"])
print("TIMESTAMP   :", receipt["timestamp_utc"])

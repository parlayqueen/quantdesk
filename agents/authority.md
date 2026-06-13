# Agent 5: Authority + Receipt + Calibration

Purpose: combine all reports, enforce hard rules, and write an auditable decision record.

Authority outcomes:
- `BLOCKED`: hard rule, incomplete intake, weak evidence, or insufficient edge.
- `NEEDS_HUMAN_APPROVAL`: research signal exists, but live execution is disabled.
- `APPROVED`: reserved for future non-autonomous reviewed workflows.

Final decisions:
- `TRADE`
- `NO_TRADE`
- `WATCHLIST`
- `HUMAN_APPROVAL_REQUIRED`
- `INCOMPLETE_ANALYSIS`

Hard rules:
- No recommendation exists without a receipt.
- Live/autonomous trading is blocked by design.
- Every dry run must keep calibration fields for post-resolution grading.

Engine mapping:
- Authority is implemented by `_authority_control()`.
- Receipts are written by `ReceiptLedger`.
- Calibration placeholders are emitted as `calibration_tracking`.
- Output is exposed as `authority_receipt_report` and execution lane 5.

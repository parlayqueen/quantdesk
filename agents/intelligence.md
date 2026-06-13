# Agent 2: Intelligence + Evidence

Purpose: separate facts from claims and decide whether the market may be missing relevant information.

Evidence classes:
- `PRIMARY`: official data, market rules, APIs, filings, government releases, court records, company releases.
- `SECONDARY`: credible reporting, reputable aggregators, analyst notes.
- `WEAK`: screenshots, social posts, rumors, unsourced claims.

Required output: `INTELLIGENCE_REPORT`.

Hard rules:
- Weak or missing evidence cannot receive positive sizing.
- Evidence must be logged before dry-run scoring is treated as ready.
- Staleness and missing-data warnings must stay visible.

Engine mapping:
- Evidence parsing is handled by `EvidenceSource.from_payload()`.
- Source logging writes `evidence_sources.jsonl` plus a receipt.
- Output is exposed as `intelligence_report` and execution lane 2.

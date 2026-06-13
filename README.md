# quantdesk

Institutional forecasting, intelligence, calibration, risk management, and capital allocation platform for probabilistic decision making.

Quant Desk is a research-and-scoring module for identifying mispriced prediction markets, estimating fair probability, calculating expected value, and ranking dry-run opportunities.

Live or autonomous trading is disabled. The module only supports market intake, resolution parsing, evidence-source logging, EV scoring, capped Kelly sizing, dry-run tracking, human approval metadata, loss-limit enforcement, and receipts.

The active institutional prompt is:

`quant_desk_module/prompts/quant_desk_institutional_agent.md`

The v4 build contract is:

`prompts/quant_desk_v4.md`

The v4 prompt bundle is implemented as five execution lanes:

1. `market_structure_report`
2. `intelligence_report`
3. `probability_edge_report`
4. `risk_portfolio_report`
5. `authority_receipt_report`

Run the dry-run research scorer with:

```sh
PYTHONPATH=. python scripts/run_research.py examples/example_market.json --out outputs/latest_research.json
```

Run tests:

```sh
PYTHONPATH=. python tests/test_research_agent.py
```

The scorer writes `data/evidence_sources.jsonl`, `data/dry_runs.jsonl`, and `data/receipts.jsonl`. A blocked live-trade request can be receipted with:

```sh
python scripts/run_research.py examples/example_market.json --request-live-trade
```

Verify the receipt hash chain:

```sh
python scripts/verify_receipts.py
```

Validate an analysis artifact:

```sh
python scripts/validate_analysis.py outputs/latest_research.json
```

Audit an analysis against the receipt ledger:

```sh
python scripts/audit_analysis.py outputs/latest_research.json
```

The audit validates the analysis structure, verifies the receipt hash chain, confirms every listed action receipt is present in the ledger, and checks `data/receipts/decision_receipts.csv` links the analysis to its `research_score` receipt.

Build a review-only queue from local scanner output:

```sh
python scripts/scan_polymarket.py
python scripts/dispatch.py
```

The Polymarket scanner ranks markets for human research using live Gamma market data: CLOB volume/liquidity, open interest, bid/ask spread, order acceptance, resolution quality, price tradability, short-term price moves, event-risk penalties, and cluster diversification so repeated variants from the same event family do not dominate the high-priority queue.

Pull direct research content into receipt-backed local artifacts:

```sh
python scripts/pull_content.py search "World Cup" --limit 5
python scripts/pull_content.py market-slug will-spain-win-the-2026-fifa-world-cup-963 --order-book --max-books 1
python scripts/content_api_server.py --host 127.0.0.1 --port 8793
```

The direct content API is read-only. It writes pulled payloads to `data/content_pulls/`, appends `data/content_pulls/content_pulls.jsonl`, and receipts every pull as `content_pull`.

Log a resolved dry-run outcome and update calibration metrics:

```sh
python scripts/calibration.py outputs/latest_research.json --outcome 1 --lesson "Resolution matched the base case."
```

Outcome grading also updates `data/reliability/source_reliability.csv` for the evidence sources that influenced the forecast. Calibration rows now include probability buckets, market-price baseline Brier score, and Brier skill versus the market-implied probability so dry-run results can be judged against the venue price instead of raw forecast error alone.

Scanner and queue outputs are review-only. They do not authorize execution.

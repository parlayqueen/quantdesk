# quantdesk

Institutional forecasting, intelligence, calibration, risk management, and capital allocation platform for probabilistic decision making.

Quant Desk is a research-and-scoring module for identifying mispriced prediction markets, estimating fair probability, calculating expected value, and ranking dry-run opportunities.

Live or autonomous trading is disabled. The module only supports market intake, resolution parsing, evidence-source logging, EV scoring, capped Kelly sizing, dry-run tracking, human approval metadata, loss-limit enforcement, and receipts.

The active institutional prompt is:

`quant_desk_module/prompts/quant_desk_institutional_agent.md`

Run the dry-run research scorer with:

```sh
python scripts/run_research.py examples/example_market.json --out outputs/latest_research.json
```

Run tests:

```sh
python -m unittest discover -s tests
```

The scorer writes `data/evidence_sources.jsonl`, `data/dry_runs.jsonl`, and `data/receipts.jsonl`. A blocked live-trade request can be receipted with:

```sh
python scripts/run_research.py examples/example_market.json --request-live-trade
```

# Agent 1: Market Intake + Resolution

Purpose: turn a raw market into a structured, auditable market contract.

Required inputs:
- market
- platform
- side
- current_market_price
- bid
- ask
- spread
- liquidity
- volume
- time_horizon
- resolution_criteria

Required output: `MARKET_STRUCTURE_REPORT`.

Hard rules:
- Missing price means `INCOMPLETE_ANALYSIS`.
- Missing resolution criteria means maximum final decision is `WATCHLIST`.
- Settlement source, dates, wording traps, and platform/oracle risk must be explicit.

Engine mapping:
- Implemented in `QuantDeskAgent._build_prompt_reports()`.
- Resolution parsing is implemented by `parse_resolution_criteria()`.
- Output is exposed as `market_structure_report` and execution lane 1.

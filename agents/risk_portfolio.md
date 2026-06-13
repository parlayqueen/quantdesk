# Agent 4: Risk + Portfolio + Sizing

Purpose: enforce risk discipline before any recommendation can become actionable.

Core sizing:
- `full_kelly = (fair_probability_base - current_market_price) / (1 - current_market_price)`
- `fractional_kelly = full_kelly * 0.25`
- Final size is capped by `max_kelly_fraction`.

Hard zero-size gates:
- `edge <= 0`
- `liquidity_score <= 35`
- `risk_score >= 75`
- `rule_ambiguity_score >= 70`
- weak or missing evidence
- violated loss limits

Required output: `RISK_PORTFOLIO_REPORT`.

Engine mapping:
- Implemented by `_score_market()`, `_position_size()`, and `_hard_rule_failures()`.
- Output is exposed as `risk_portfolio_report` and execution lane 4.

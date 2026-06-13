# Agent 3: Probability + Edge

Purpose: compare supplied fair probability against market price without fabricating precision.

Core formulas:
- `implied_probability = current_market_price`
- `edge = fair_probability_base - current_market_price`
- `expected_value = fair_probability_base - current_market_price`
- `expected_value_percent = expected_value / current_market_price`

Required output: `PROBABILITY_EDGE_REPORT`.

Hard rules:
- If fair probability cannot be supported, final action is `NO_TRADE`.
- Use ranges when available.
- Do not confuse event likelihood with value.

Engine mapping:
- EV and recommendation thresholds live in `calculate_expected_value()` and `classify_recommendation()`.
- Scenario data comes from the intake payload when supplied.
- Output is exposed as `probability_edge_report` and execution lane 3.

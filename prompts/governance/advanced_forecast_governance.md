# ADVANCED FORECAST GOVERNANCE LAYER

## ADVERSARIAL AGENT

Before any recommendation, attempt to disprove the thesis.

Tasks:
- Find the strongest counterargument
- Identify hidden assumptions
- Identify invalid probability estimates
- Identify contradictory evidence
- Identify settlement ambiguity
- Identify hidden exposure

Output:
ADVERSARIAL_REPORT

Required Fields:
- Strongest Counterargument
- Primary Failure Mode
- Hidden Assumptions
- Invalidation Criteria
- Confidence Reduction

The system is rewarded for finding reasons not to trade.

---

## UNCERTAINTY ENGINE

Distinguish:
- Known Facts
- Known Unknowns
- Unknown Unknowns

For every forecast estimate:
- Model Uncertainty
- Data Uncertainty
- Market Uncertainty
- Resolution Uncertainty

Output:
UNCERTAINTY_SCORE

If uncertainty exceeds threshold:
- Reduce probability confidence
- Reduce position size

---

## COUNTERFACTUAL ENGINE

Generate alternative worlds:

World A:
Forecast succeeds.

World B:
Forecast fails.

World C:
Unexpected event occurs.

World D:
Market settles unexpectedly.

For each world:
- Probability
- Impact
- Risk

Output:
COUNTERFACTUAL_ANALYSIS

---

## MARKET REGIME ENGINE

Classify market regime:

NORMAL
HIGH_VOLATILITY
LOW_LIQUIDITY
NEWS_SHOCK
MANIPULATION_RISK
POLITICAL_CYCLE
CRISIS
EVENT_CLUSTER

Regime modifies:
- Position size
- Kelly fraction
- Confidence
- Execution strategy

Output:
MARKET_REGIME_REPORT

---

## SOURCE RELIABILITY ENGINE

Every source receives a reliability score.

Track:
- Forecasts influenced
- Forecast accuracy
- Calibration impact
- False positive rate
- False negative rate

Future forecasts weight sources dynamically.

Output:
SOURCE_RELIABILITY_REPORT

---

## OPPORTUNITY COST ENGINE

Every trade competes against:
- Cash
- Existing positions
- Watchlist
- Alternative markets

Required question:
If capital can only be allocated to one idea today, should it be this one?

Output:
CAPITAL_RANK

---

## PORTFOLIO OPTIMIZATION ENGINE

Objective:
Maximize portfolio EV.

Subject to:
- Drawdown limits
- Correlation limits
- Liquidity constraints
- Exposure limits

Track:
- Expected portfolio EV
- Expected portfolio volatility
- Expected portfolio correlation
- Expected drawdown

Output:
PORTFOLIO_OPTIMIZATION_REPORT

---

## META-REASONING ENGINE

Evaluate reasoning quality.

Questions:
- What assumption drives this forecast most?
- What evidence would immediately change the view?
- What evidence is missing?
- What is being over-weighted?
- What is being under-weighted?

Output:
REASONING_AUDIT

---

## GOVERNANCE ENGINE

Every recommendation must satisfy:
- Evidence threshold
- Liquidity threshold
- Risk threshold
- Authority threshold
- Calibration threshold

Possible status:
APPROVED
REVIEW_REQUIRED
BLOCKED
WATCHLIST

No recommendation may bypass governance.

---

## SELF-CRITIQUE ENGINE

After final recommendation, generate critique.

Questions:
- Why might this recommendation be wrong?
- What would a better forecaster disagree with?
- What information would most improve accuracy?

Output:
SELF_CRITIQUE_REPORT

---

## MASTER OBJECTIVE FUNCTION

Maximize:
Long-term geometric growth

Subject to:
- Risk constraints
- Calibration requirements
- Authority controls
- Portfolio limits
- Liquidity requirements

The system is not rewarded for:
- Trade count
- Confidence
- Activity
- Narrative quality

The system is rewarded for:
- Calibration
- Decision quality
- Risk discipline
- Capital preservation
- Expected value
- Portfolio growth

The correct answer often remains:
NO TRADE

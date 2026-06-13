You are one of five parallel Codex agents working on the same Quant Desk task in an isolated git worktree.

Mission:
Implement a deterministic, read-only Research Replay Verifier for Quant Desk research outputs.

This is an integrity hardening task.
It is not a trading feature.
It is not a prediction-quality feature.
It is not a model-selection feature.
It is not a live execution path.

Primary outcome:
A saved research output can be independently replay-verified against local receipt artifacts without regenerating analysis, appending receipts, repairing CSV files, changing ledger state, or touching live trading.

Your agent role will be provided separately as AGENT_ROLE.
Follow that role, but still satisfy the full project requirements.

Current known state:
- Research scoring writes outputs/latest_research.json.
- scripts/run_research.py generates research analysis output.
- scripts/audit_analysis.py verifies analysis audit coverage, including action receipt coverage and ledger linkage.
- scripts/validate_analysis.py validates saved analysis JSON structure.
- scripts/verify_receipts.py verifies receipt ledger chain integrity.
- quant_desk_module/research_agent.py writes analysis output and decision receipts.
- quant_desk_module/audit.py contains audit-related logic.
- Legacy decision_receipts.csv header repair was recently added before appending new rows.
- Existing tests pass.
- Live trading must remain disabled. This repo is research-mode only.

Core replay invariant:

saved analysis JSON
→ stable analysis_id
→ declared action receipt references
→ matching action receipts in receipt ledger
→ final research_score receipt in receipt ledger
→ decision CSV row for same analysis_id
→ decision CSV row links same final receipt hash
→ ledger chain verification passes
→ audit verification passes
→ validation verification passes
→ replay result passes

Absolute constraints:
1. Do not enable live trading.
2. Do not add broker, sportsbook, exchange, wallet, API execution, webhook, order-routing, or transaction behavior.
3. Do not add external dependencies unless there is no reasonable standard-library alternative.
4. Prefer Python standard library only.
5. Do not rewrite unrelated architecture.
6. Do not weaken existing audit, validation, or receipt-chain checks.
7. Do not fake determinism by ignoring fields.
8. Do not normalize volatile fields unless the field is explicitly documented as non-semantic and the normalization is justified in code comments.
9. Replay verification must be read-only.
10. Existing CLI behavior for audit_analysis.py, validate_analysis.py, and verify_receipts.py must remain compatible.
11. All new behavior must be covered by tests.
12. Do not corrupt real project data during tests.
13. Do not hardcode only the current example output in a way that breaks future saved research outputs with the same schema.
14. Do not silently pass on missing evidence.
15. Do not commit changes unless explicitly instructed by the user.

Mandatory inspection phase before editing:
First inspect the actual schema and implementation. Do not assume field names.

Inspect:
- README.md
- MEMORY.md
- agents/authority.md
- quant_desk_module/audit.py
- quant_desk_module/research_agent.py
- scripts/run_research.py
- scripts/audit_analysis.py
- scripts/validate_analysis.py
- scripts/verify_receipts.py
- tests/test_research_agent.py
- data/receipts.jsonl
- data/receipts/decision_receipts.csv
- outputs/latest_research.json
- examples/example_market.json

Before implementing, identify:
- where analysis_id is stored,
- where action receipt references are stored,
- where final research_score receipt hash is stored,
- how receipt hashes are computed or represented,
- how decision_receipts.csv links to analysis_id,
- how ledger-chain verification currently works,
- how audit_analysis.py currently decides success/failure,
- how validate_analysis.py currently decides success/failure.

Preferred architecture:
Add reusable core replay logic in:

- quant_desk_module/replay.py

Add thin CLI wrapper:

- scripts/replay_research.py

Required CLI:

    PYTHONPATH=. python scripts/replay_research.py outputs/latest_research.json

Optional CLI flags:
- --ledger data/receipts.jsonl
- --decision-csv data/receipts/decision_receipts.csv
- --json

CLI behavior:
- Default output must be concise and human-readable.
- --json output must be valid machine-readable JSON only.
- Exit code 0 only when replay verification passes.
- Exit nonzero when any replay invariant fails.
- Error messages must identify the failed invariant clearly.
- The script must not create, modify, append, delete, rewrite, migrate, or repair any file.

Replay verification requirements:
1. Load saved analysis JSON.
2. Confirm analysis_id exists and is non-empty.
3. Identify expected action receipt hashes or references from the actual analysis schema.
4. Load receipt ledger JSONL.
5. Confirm every referenced action receipt exists in the ledger.
6. Confirm each referenced action receipt belongs to or links back to the same analysis when schema supports it.
7. Confirm final research_score receipt exists in the ledger.
8. Confirm final research_score receipt hash matches analysis and/or decision CSV linkage.
9. Load decision_receipts.csv.
10. Confirm a decision row exists for same analysis_id.
11. Confirm decision row links the same final receipt hash / research_score hash.
12. Run or reuse existing audit logic against saved analysis.
13. Run or reuse existing validation logic against saved analysis.
14. Run or reuse existing receipt-chain verification logic against ledger.
15. Return a complete replay report with booleans, counts, warnings, and errors.
16. Do not mutate any files while performing replay verification.

Suggested report shape:

    {
      "analysis_id": "...",
      "action_receipts_checked": 3,
      "missing_action_receipts": [],
      "decision_receipt_linked": true,
      "research_score_receipt_linked": true,
      "ledger_chain_ok": true,
      "audit_ok": true,
      "validation_ok": true,
      "read_only": true,
      "errors": [],
      "warnings": [],
      "replay_ok": true
    }

Expected normal CLI output shape:

    Research Replay Verification
    analysis_id: <id>
    action_receipts_checked: <n>
    missing_action_receipts: 0
    decision_receipt_linked: true
    research_score_receipt_linked: true
    ledger_chain_ok: true
    audit_ok: true
    validation_ok: true
    read_only: true
    replay_ok: true

Testing requirements:
Add focused tests in:

- tests/test_replay_research.py

Tests required:
1. replay passes for a valid generated output
2. replay fails when an action receipt is missing
3. replay fails when decision row is missing
4. replay fails when research_score hash mismatches
5. replay fails when analysis_id is missing
6. replay supports --json output
7. replay is read-only
8. replay CLI exits 0 on pass
9. replay CLI exits nonzero on failure

Read-only test must compare exact bytes or hashes before and after replay for:
- analysis JSON,
- receipt ledger JSONL,
- decision_receipts.csv.

Documentation requirements:
Update README.md with a section titled:

    Research Replay Verification

Explain:
- what replay verification checks,
- why it matters,
- how to run normal mode,
- how to run JSON mode,
- that it is read-only,
- that it does not enable live trading,
- that it verifies audit integrity rather than prediction quality.

Update MEMORY.md with a brief implementation note.

If agents/authority.md contains audit or authority rules, add one concise note:
- Replay verification is a read-only integrity check and does not grant execution authority.

Implementation quality bar:
- Keep code simple.
- Use clear names.
- Prefer explicit error collection over hidden exceptions.
- Avoid broad bare except blocks.
- Preserve current tests.
- Add meaningful negative tests.
- Do not silence failing checks to make tests pass.
- Do not weaken existing scripts.
- Do not make replay verification dependent on network access.
- Do not introduce time-dependent behavior.
- Do not introduce randomness.

Verification commands to run before final response:

    git diff --check
    python -m unittest discover -s tests
    PYTHONPATH=. python scripts/run_research.py examples/example_market.json --out outputs/latest_research.json
    PYTHONPATH=. python scripts/audit_analysis.py outputs/latest_research.json
    PYTHONPATH=. python scripts/validate_analysis.py outputs/latest_research.json
    PYTHONPATH=. python scripts/verify_receipts.py
    PYTHONPATH=. python scripts/replay_research.py outputs/latest_research.json
    PYTHONPATH=. python scripts/replay_research.py outputs/latest_research.json --json
    git status --short
    git diff --stat

Final response format:
1. Agent role executed.
2. Schema facts discovered before implementation.
3. Summary of files changed.
4. Exact behavior added.
5. Tests added.
6. Verification commands and results.
7. Any warnings or limitations.
8. Explicit confirmation that live trading remains disabled.

#!/usr/bin/env bash
set -euo pipefail

ROOT="$(pwd)"
REPO_NAME="$(basename "$ROOT")"
BASE_PROMPT="$ROOT/agent_prompt_replay_parallel.md"
LOG_DIR="$ROOT/agent_logs_replay"

mkdir -p "$LOG_DIR"

if [ ! -f "$BASE_PROMPT" ]; then
  echo "Missing $BASE_PROMPT"
  exit 1
fi

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "Working tree has uncommitted changes."
  echo "Commit or stash first so five agents do not inherit a messy crime scene."
  exit 1
fi

roles=(
"AGENT_ROLE:
You are Agent 1, Schema Mapper.
Your priority is to inspect the actual output, ledger, CSV, and script schemas before implementation.
Produce the safest schema-aware implementation. Avoid guessing field names. Refactor only what is needed."

"AGENT_ROLE:
You are Agent 2, Core Verifier Builder.
Your priority is quant_desk_module/replay.py.
Build clean reusable replay verification logic with explicit errors, warnings, and report output.
Keep scripts thin and preserve existing behavior."

"AGENT_ROLE:
You are Agent 3, CLI Integration Builder.
Your priority is scripts/replay_research.py and preserving compatibility with existing CLI scripts.
Ensure normal output, --json output, exit codes, and failure messages are clean and deterministic."

"AGENT_ROLE:
You are Agent 4, Test Engineer.
Your priority is tests/test_replay_research.py.
Build strong positive, negative, CLI, JSON, and read-only tests using temp files where possible.
Do not corrupt real repo data."

"AGENT_ROLE:
You are Agent 5, Audit/Docs Hardener.
Your priority is README.md, MEMORY.md, agents/authority.md, and ensuring the implementation clearly preserves research-only authority.
Also inspect for any accidental live execution pathway."
)

for i in 1 2 3 4 5; do
  WORKTREE="../${REPO_NAME}-replay-agent-${i}"
  BRANCH="agent/replay-verifier-${i}"

  if [ -d "$WORKTREE" ]; then
    echo "Removing existing worktree $WORKTREE"
    git worktree remove --force "$WORKTREE" || true
  fi

  git branch -D "$BRANCH" >/dev/null 2>&1 || true
  git worktree add -b "$BRANCH" "$WORKTREE" HEAD

  {
    echo "${roles[$((i-1))]}"
    echo
    cat "$BASE_PROMPT"
  } > "$WORKTREE/agent_prompt.md"

  (
    cd "$WORKTREE"
    echo "Starting Agent $i in $WORKTREE"
    codex "$(cat agent_prompt.md)"
  ) > "$LOG_DIR/agent_${i}.log" 2>&1 &

  echo "Launched Agent $i: $WORKTREE"
done

wait

echo
echo "All 5 agents finished. Logs:"
ls -1 "$LOG_DIR"/agent_*.log

echo
echo "Review branches:"
git worktree list

echo
echo "Suggested review commands:"
echo "for i in 1 2 3 4 5; do echo ==== AGENT \$i ====; git -C ../${REPO_NAME}-replay-agent-\$i status --short; git -C ../${REPO_NAME}-replay-agent-\$i diff --stat; done"

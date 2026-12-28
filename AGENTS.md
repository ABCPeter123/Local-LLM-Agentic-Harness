# Project instructions

This checkout is the active JARVIS + Freefall workspace. Keep the checkout at
`E:\workspace\jarvis-freefall`. Do not move it or edit the separate upstream
checkout at `E:\freefall` unless the user specifically asks.

## Agent workflow

Start with `E:\workspace\jarvis-freefall\PROJECT_GRAPH.md` for a compact project map. Read only the linked
files and recent evidence relevant to the task, then update the map when an
entry point or verified project invariant changes. Check source for current behavior.

Use local Qwen as the first worker when available. Give it one bounded task at a
time, relevant files and explicit acceptance checks. Require tool output, diffs,
and test evidence for completion. Keep handoffs concise and compact history
before approaching the actual server context limit. Do not assume the configured
32k context is available until the server reports it.

Use Codex for architecture, integration review, and tasks Qwen cannot resolve
after a focused retry. Use Gemini for an independent review when the impact is
high, the requirements are ambiguous, or the first review leaves a meaningful
disagreement. Check available five-hour usage before remote work and reserve
capacity for blockers. Send reviewers the goal, constraints, relevant diff,
checks, and specific unresolved questions. Avoid duplicate reviews by default.
Only claim delegation when the agent actually ran and returned its results.
Use low-cost paid models and low reasoning effort when a paid agent is needed.
Never select high-spending models or high effort unless the user explicitly
changes that preference. Confirm the actual selection before invoking an agent.

### Hands-free multi-agent delegation (`delegate.ps1` / `agent_delegate.py`)

For 100% hands-free delegation (no TUI, no Orca `provider_unsupported` startup drops,
no permission prompts, automatic local Qwen slot locking, and built-in low-effort cost
guardrails), use `.\delegate.ps1` from `E:\workspace\jarvis-freefall`:

```powershell
# Check all CLIs (qwen, codex, agy) and shared local Qwen server
.\delegate.ps1 doctor

# Single hands-free delegation (qwen, codex, or gemini)
.\delegate.ps1 run --agent qwen --mode read-only --task "<bounded task>"
.\delegate.ps1 run --agent gemini --effort low --mode read-only --task "<review packet>"
.\delegate.ps1 run --agent codex --effort low --mode read-only --task "<review packet>"

# Full hands-free worker -> reviewer chain in one command
.\delegate.ps1 chain --worker qwen --reviewer gemini --effort low --worker-mode read-only --task "<bounded task>"
```

Audit logs (with secrets redacted) are written to `E:\workspace\jarvis-freefall\jarvis-data\state\delegations`.
High-cost reasoning efforts (`high`, `xhigh`, `max`, `ultra`) are blocked by default unless `--allow-high-cost` is explicitly passed.

### Orca automatic delegation rules

When delegating work inside an Orca terminal (`ORCA_TERMINAL_HANDLE` set):

- Use the exact installed Orca agent IDs from `orca agent installed --json`:
  - `qwen-code` (default local worker; never pass `--agent qwen`, which fails with `agent_unconfigured`)
  - `codex` (use a low-cost model with `--effort low` unless overridden)
  - `antigravity` (use `gemini-4-hydrogen` or `gemini-helium` with `--effort low` unless overridden)
  - `claude` is currently signed out.
- Never silently fall back to `codex` or `antigravity` when the task asked for local `qwen-code`.
- Start a worker with:
  ```powershell
  orca orchestration worker-start --environment local --worktree current --agent <id> --spec "<bounded task>" --json
  ```
- Report completion from a worker using the Orca CLI (never an internal `send_message` tool):
  ```powershell
  orca orchestration send --from <your-term-handle> --type worker_done --subject '<short status>' --body '<3-sentence summary>' --task-id <task-id> --dispatch-id <dispatch-id> --outcome succeeded
  ```
- Delivery caveat for `qwen-code`: Orca currently reports `provider_unsupported` for `qwen-code` prompt delivery and can leave a newly launched worker at an empty prompt even when `stage: input_accepted`. After starting a `qwen-code` worker, verify it actually received the task via `orca orchestration worker-read --dispatch <dispatch-id>` (or `orca terminal read`). If it stayed idle at an empty prompt, send the brief (`orca orchestration brief --dispatch <dispatch-id>`) with `orca terminal send --terminal <handle> --text ... --enter`.
- For hands-free automatic prompt delivery and completion wakeup without manual terminal checks, use a natively supported worker (`antigravity` or `codex` with low effort).

Before changing code, inspect the latest relevant logs under
`E:\workspace\jarvis-freefall\jarvis-data\state` and follow the failure evidence. Keep JARVIS
and Freefall on the shared local model/runtime path. Avoid adding task-specific
desktop tools when a general orchestration or verification improvement solves
the problem.

Run unit tests and evaluation suite:

```powershell
cd E:\workspace\jarvis-freefall

# Run unit tests
python -m unittest test_agent test_adaptive test_smart test_orchestrator -v

# Run evaluation suite
python evaluate_v7.py --allow-execute-generated-code --budget-min 3
```

## Staged Execution

```powershell
python orchestrator.py "Fix the failing tests" --workspace "E:\MyProject" --write --verify-python tests.py --budget-min 3
```

## Advisor Mode (Optional)

```powershell
python evaluate_v7.py --advisor --allow-execute-generated-code --budget-min 3
```

## Resume Interrupted Runs

```powershell
python evaluate_v7.py --resume-run "E:\LocalAI\agent-evaluation-v7\20261217-110707" --allow-execute-generated-code --budget-min 3
```

## Project Execution (V8)

```powershell
python project_runner.py --workspace "E:\workspace" --manifest "E:\workspace\approved.json" --allow-execute-generated-code
```

**Key files to run:**
- `test_agent.py` - Agent unit tests
- `evaluate_v7.py` - Full evaluation suite
- `orchestrator.py` - Task execution with verification
- `project_runner.py` - Multi-task project management
- `agent.py` - Core agent implementation

Run from the **E:\workspace\jarvis-freefall** directory. Models and runtime are stored under **E:\workspace\jarvis-freefall\jarvis-data**.

Always include the PowerShell commands to start JARVIS in the final response
after project work.

```powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1
```

# Local Agent V6: targeted context and verified multi-step work

Extract `agent-v6` into `E:\LocalAI`. Preserve V5. V6 reuses the same PascalForge b13171 runtime and Qwen3.5-4B Q4_0 MTP2 weights, 8192 context, full offload, 128/64 batching and Q8 KV cache. No new downloads or dependencies. Stop other inference servers before running. Thermal cutoff remains 85 C.

```powershell
cd E:\LocalAI\agent-v6
python -m unittest test_agent test_adaptive test_smart -v
python evaluate_v6.py --allow-execute-generated-code --budget-min 4
```

The paired test runs three tasks in both V5-compatible mode and V6 mode, alternating order, on freshly generated independent fixtures. Four-minute soft budget is checked between tasks; in-progress calls or verification may exceed it. For only three V6 runs use `--v6-only --budget-min 3`. Tests execute generated Python with your account privileges, not in a sandbox. Use a disposable account or VM for isolation. The trusted tests are outside editable workspace. Results and checkpoint records are under `E:\LocalAI\agent-evaluation-v6`. `paired.json` compares completed pairs; `results.json` is written after each task. An interrupted run may have only results.json.

V6 supplies up to three small complete relevant source files, with exact revision hashes, in the initial context. Maximum source section budget is 2400 characters. Files outside the budget are not considered read for edits. It preserves stale-file checks, restricted paths, reparse-point protections and backups. The lexical index remains bounded and may miss relevant files. Empty workspaces receive an explicit direct-creation hint. The recall tool is omitted initially if no saved notes exist and the task does not request memory. Equivalent list/search requests normalize their default paths; search keys are case-insensitive. When the model records a plan, a final answer with outstanding steps receives up to two corrective prompts, then the task remains incomplete. This is a self-reported plan, not an independent proof that requirements are satisfied. Existing test gate still runs. Failure evidence is retained during context compaction. Neither passing tests nor plan status prove full correctness. No model routing changes or new larger model are included.

```powershell
python agent.py "Fix the failing tests" --workspace "E:\MyProject" --write --verify-python tests.py
```

Use `--no-smart` to select V5 behavior, or `--no-adaptive` to disable adaptive features as well. New V6 checkpoints record the selected mode; do not mix modes on resume. Optional existing GGUF fallback remains available via `--fallback-model`, `--fallback-layers`, `--fallback-steps`; it is not yet live validated. `evaluate.py` remains the original V5 suite; use `evaluate_v6.py` for the new features. MCP remains optional and explicitly approved. The existing runtime and tuned parameters are not automatically modified.

Local software tests: 40 passed, one Windows-only junction test skipped, zero failures (Linux). Windows/live-model results still pending. The paired test is a small screening study, not a statistical guarantee of improvement.

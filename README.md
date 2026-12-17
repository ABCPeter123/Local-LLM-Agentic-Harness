# Local LLM Agentic Harness: V7

Source-only repository. Keep models, runtimes, caches, benchmarks, agent state and logs under E:\LocalAI outside this checkout. Do not commit local secrets or MCP credentials.

V7 preserves the winning PascalForge b13171, Qwen3.5-4B Q4_0 MTP2, full GPU offload, 8192 context, 128/64 batch and Q8 cache. No downloads by default.

## Quick start

```powershell
cd E:\LocalAI\Local-LLM-Agentic-Harness
python -m unittest test_agent test_adaptive test_smart test_orchestrator -v
python evaluate_v7.py --allow-execute-generated-code --budget-min 3
```

The default evaluation tests the previously interrupted three-file order-policy case only. Generated code runs with your OS privileges, not in an OS sandbox. Use a disposable account or VM for isolation.

## Staged execution

Fast executor: six calls. Deeper same-model reasoning: six additional calls. Optional larger local GGUF: ten additional calls. One server at a time; stage transitions reload the engine and lose KV cache. Adaptive thinking can also activate during the fast stage. Task files, receipts, verification and checkpoint state persist. Passing tests does not prove general correctness.

At 80 C the agent checks for cooling to 75 C before generation; the existing 85 C cutoff stays active. One automatic restart per stage after a measured thermal cutoff, provided no tool operation is pending. Telemetry failures stop rather than trigger a restart. Retries share the stage call budget. The wall-time budget is soft: server startup, cooldown, tokenization and verification may extend it.

## Optional stronger model

```powershell
python prepare_reasoner.py --download
```

This explicitly authorizes downloading the approximately 5.87 GB Qwen3.5-9B Q4_K_M candidate, with checksum validation and existing model reuse. Run the larger-model-only test command printed by the downloader. To test routing, use the same path with evaluate_v7.py --fallback-model instead. Initial fallback uses 18 GPU layers and no MTP. Performance, memory compatibility and reasoning improvements remain unverified on the target laptop.

## Real work

```powershell
python orchestrator.py "Fix the failing tests" --workspace "E:\MyProject" --write --verify-python tests.py --budget-min 3
```

Use --resume with a checkpoint from the same workspace state directory and the same task, permissions and verification command. Unresolved tool operations require manual inspection, not automatic replay. Never run concurrent model servers. Original agent.py and evaluate_v6.py commands remain available. For V6 details see V6.md.

## Validation

Local Linux software suite: 55 passed, one Windows-only test skipped. Actual CUDA inference, thermal recovery, and larger-model routing still need live Windows validation.

Model source: https://huggingface.co/unsloth/Qwen3.5-9B-MTP-GGUF/blob/main/Qwen3.5-9B-Q4_K_M.gguf

## V7.1: verification outside inference

At a stage boundary or confirmed thermal shutdown, the controller can verify modified files with the already authorized command after the server exits. It does not replay pending operations or declare success with unfinished recorded plan steps. Passing tests are evidence of tested behavior, not proof of every requirement. On resume it reruns the verifier before starting a model; a passing task needs no additional inference. Verification runs with your OS privileges.

To recover the previously interrupted order-policy evaluation, use the actual run directory:

```powershell
python evaluate_v7.py --resume-run "E:\LocalAI\agent-evaluation-v7\20261217-110707" --allow-execute-generated-code --budget-min 3
```
Original results.json is retained; results-resumed.json records the new outcome. Use a fresh run for comparing the 9B model independently.

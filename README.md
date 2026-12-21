# Local LLM Agentic Harness: V7

For the browser-based local assistant, voice controls and autonomous tools, see [JARVIS.md](JARVIS.md). For K2 launch and comparison commands, see [K2_TESTING.md](K2_TESTING.md).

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

## V7.2: short 9B diagnostic and bounded reasoning

The previous live 9B trial loaded the model but timed out before completing its first unrestricted thinking request. Measure inference before running another full agent task:

```powershell
python reasoner_probe.py --budget-min 3
```

The probe reuses the already downloaded Qwen3.5-9B checkpoint at the default path. It compares 18 GPU layers with MTP off and depth 2, using a 64-token code-generation request and a 96-token native tool-call request per profile, with thinking disabled. The tool is checked but not executed; the code sample is not a correctness evaluation. Results, including timing, temperature, memory usage and tool-call validity, are saved under E:\LocalAI\benchmarks-reasoner. Use --model for an alternate local GGUF or --no-mtp for a baseline-only run. The budget is soft; startup and cleanup may extend it. Stop on a thermal or runtime interruption rather than continuing blindly.

The staged 9B executor now defaults to --reasoning-budget 96 (verified in the pinned upstream server documentation, checked against the installed executable's help at startup) and a total maximum of 512 generated tokens per request. Optional arguments on evaluate_v7.py and orchestrator.py: --fallback-depth 0/1/2, --fallback-reasoning-budget, --fallback-output. Enable MTP only after its probe succeeds. The 4B launch parameters and token caps are unchanged. Truncated responses cannot execute partially generated tool calls. These limits can trade away reasoning quality; the larger model remains experimental.

Local validation for V7.2: five new mocked tests passed; 53 passed and one platform-specific skip in the locally available regression suite. GPU tests and real 9B inference remain pending. The V7.1 boundary-recovery behavior was confirmed on the target laptop (zero new inference calls).

## V7.3: strategic advisor routing

Live 9B probe at 18 GPU layers: MTP2 improved code generation from 4.32 to 9.02 tokens/s and tool generation from 3.94 to 10.21 tokens/s. Both native tool-call probes passed. The 64-token code prefixes matched, but were incomplete; this does not establish coding accuracy. The MTP2 run peaked at 3317 MiB VRAM and 68 C. Those short measurements do not establish sustained thermal performance. MTP2 is now the fallback default for the tested 9B model; use --fallback-depth 0 for other models without MTP.

Optional --advisor mode escalates to a single read-only 9B consultation after the fast and deep 4B stages fail to finish. The 9B receives bounded current source, the objective and recent verification evidence without tool schemas or the full conversation. Its output is capped at 320 tokens including a 96-token reasoning budget. Partial or tool-call responses are discarded. The 9B server then exits; the 4B implements justified recommendations under the original permissions. CPU-side verification remains authoritative. No additional downloads, dependencies or change to the fast model. Advisor-first is a fresh evaluation option to force the handoff even when 4B could solve the task unaided.

```powershell
$model = "E:\LocalAI\models\tournament\unsloth--Qwen3.5-9B-MTP-GGUF\Qwen3.5-9B-Q4_K_M.gguf"
python evaluate_v7.py --advisor-first --fallback-model "$model" --allow-execute-generated-code --budget-min 3
```

Normal tasks: add --advisor --fallback-model "$model" to orchestrator.py. The evaluator uses a new fixture; it does not repeat the earlier suite. The time budget is soft, and model loading, cooling and authorized verification may extend it. The advisory step may fail or run out of budget; it cannot modify files. Generated code is still not sandboxed.

Local software validation: 60 tests executed, 59 passed, one Windows-only skip, zero failures. Six new tests cover current-source retrieval, blocked secret paths, advisory output validation, one-server handoff, avoiding unnecessary consultation and rejected tool requests. Live handoff and benefit versus the fast model remain unverified.

## V7.4: persistent dependency-aware retrieval and concise advisor

Live V7.3: the 9B produced 320 tokens at 9.47 t/s but reached its output limit; no advice was injected. The 4B subsequently verified the task, with 6 executor calls and 869 executor tokens in 34.89 s including its server startup. The 83.54 s total does not establish an advisory benefit.

The advisor now uses direct generation, no thinking, a 192-token maximum and a schema-constrained JSON advice string. The pinned llama.cpp b13171 server documents JSON-schema response formatting. Incomplete, malformed or tool-call responses are rejected; diagnostic output distinguishes failure kinds and records content/reasoning lengths. This is separate from the optional larger-model executor's thinking budget. The live runtime's grammar/MTP combination still needs validation.

Repository retrieval now builds static Python import edges and heuristic relative JS/TS import edges. Both forward and reverse neighbors influence ranking, within bounded fan-out. Derived token counts, symbols and import metadata are cached in the existing local memory.sqlite by workspace and content SHA-256; fresh bytes are hashed before reuse. Removed or excluded files do not remain graph nodes. No source files are imported/executed by the index. Metadata may contain sensitive identifiers or literals from allowed source files; keep the local state private. The graph is approximate, not a complete language resolver, and dynamic imports, aliases and files outside the bounded scan may be missed.

A new billing-contract fixture contains a four-file dependency chain plus 20 unrelated files and tests arbitrary-precision integer amounts, invalid inputs and shared percentage calculations. It rejects the original fixture and passes an independently constructed reference repair. No model or runtime downloads are needed.

```powershell
python -m unittest test_project_graph test_advisor_format -q
$model = "E:\LocalAI\models\tournament\unsloth--Qwen3.5-9B-MTP-GGUF\Qwen3.5-9B-Q4_K_M.gguf"
python evaluate_v7.py --case billing-contract --advisor-first --fallback-model "$model" --allow-execute-generated-code --budget-min 3
```

The generated-code evaluation is not sandboxed. Local validation: six new graph tests and four new advisor-format tests passed. The graph regression run against the locally available V7 source passed 46 tests with one platform-specific skip. The complete latest GitHub suite, revised handoff and live model behavior have not been run locally; the modified handoff mocks are included for Windows validation.

## V7.5: verification-driven repair and focused continuation

The V7.4 billing-contract run returned valid 9B advice (57 tokens, 27.92 s), and the executor used the dependency graph. It exhausted its ten-call stage before receiving a failing test: unhashable tier input raised TypeError instead of ValueError. The task is incomplete, not verified.

Staged coding runs with at least five remaining calls, and all advisor repair/resume-repair stages, now run the already authorized verifier automatically after three changed tool batches, near the call limit, or after a change following a failed check. At most two intermediate and one final automatic checks are permitted per stage attempt. Unchanged verified revisions are not retested by this policy. Verification does not itself expand write permissions or bypass the normal completion gate. The advisor repair and focused resume-repair stages can receive a single additional three-call allowance if the current revision still fails and at least 15 seconds of the soft wall budget remain. Thermal stops retain the original guard and cannot restart an exhausted call allowance. Verification and startup may still extend the wall budget.

Resume without a fallback model when the latest authorized verifier has failed: the controller uses only the 4B model, prioritizes the concrete traceback and preserves existing work. The same failed snapshot rechecked on resume is not counted as a fresh failed repair attempt.

```powershell
git pull --ff-only
python evaluate_v7.py --case billing-contract --resume-run "E:\LocalAI\agent-evaluation-v7\20261217-123013" --allow-execute-generated-code --budget-min 2
```

The existing task and tests are reused; no model download or advisor call is needed for this resume. Only the authorized verifier is run, but generated code is not sandboxed.

Local validation: 67 tests in the available regression suite, 66 passed and one platform-specific skip, before the duplicate-failure-accounting adjustment. All eight new tests passed again after that adjustment. The changed agent/controller sources were based on the exact V7.4 Git blobs. Some other newer test modules were not present in the local regression checkout, so the full latest Windows suite and live billing recovery remain to be validated.

## V7.6: reset failed repair context

The live V7.5 resume exhausted nine model calls while preserving the same unhashable-tier exception. It also tried to read the verifier outside the workspace. The new focused repair mode archives the old checkpoint locally, clears stale conversational context, retains the objective and workspace state, and extracts current source around traceback frames inside the workspace. It supplies a generic diagnostic for unhashable-value exceptions, not a fixture-specific patch. For the first two focused calls, broad exploration and adaptive reasoning escalation are disabled when a source frame is available. The ordinary tools return afterward. A repeated error signature after an automatic verification can trigger one additional context reset per stage attempt. No verification rule, test fixture, write permission or inference configuration changes.

Resume the existing billing case using the V7.5 command. The previous source and tests are retained. The local regression suite ran 67 tests (66 passed, one platform skip), and four new focused-repair tests subsequently passed. The tests use mocked inference and real authorized Python subprocess verification; live model behavior remains unverified. The available local suite does not include every newer GitHub test module. History archives remain in local state and may contain sensitive source; do not commit them.

## V8: persistent project execution

V7.6 recovered the billing-contract task in six additional calls, 465 tokens and 40.86 seconds, with authorized verification exit 0. The task took 26 calls across all attempts. Focused traceback context now displays workspace-relative paths and labels external verifier frames, without changing filesystem permissions.

V8 introduces project_runner.py: a user-authored manifest describes a DAG of up to 100 tasks, with explicit objectives, dependencies and trusted external Python verifier scripts. The scheduler stores status, attempts, checkpoint paths, model counters and verification outcomes locally under E:\LocalAI\agent-projects. Only verified dependencies unlock downstream tasks. The existing staged executor runs each task, with optional --fallback-model for initial advisory routing. An explicit --retry TASK resumes incomplete or interrupted tasks using only the fast model when the checkpoint is safe. One workspace lock per LocalAI root prevents overlapping project-runner sessions. The manifest and verifier contents are fingerprinted; changed manifests or verifier files require a new manifest path. No automatic replay of unresolved operations.

Prepare a new two-task demo:

```powershell
git pull --ff-only
python project_demo.py
```

The script prints exact status and run commands for the newly created demo workspace. It does not start inference. Run the printed command to authorize generation and test execution. Use --max-tasks 1 to run a single task, then the same run command to continue, or --retry TASK for a safe incomplete checkpoint. The default demo runs at most two tasks with a soft two-minute budget per task. No additional downloads are needed.

Limitations: the planner is currently user-authored, not automatically generated; verified task statuses record historical test results, not proof that later changes preserve earlier behavior. Include cumulative integration tests in downstream tasks. Model-generated code executes with your OS privileges, not in a sandbox. A hard crash may leave a stale lock or a running task requiring manual inspection; the runner deliberately refuses to replay ambiguous operations. Locks coordinate this project runner within the same LocalAI root, not external editors or separate agent processes.

Available local regression suite: 80 tests executed, 79 passed and one Windows-specific skip. New project scheduling and relative-traceback checks passed. Some newer GitHub test modules are absent from the local checkout. Model handoff across project tasks still needs a live Windows test.

## V8.1: local project planner and verified early completion

The V8 live demo verified both dependent tasks in one attempt each, with eight total model calls and 621 generated tokens. V8.1 adds a no-tools, schema-constrained local planning stage. Given an objective and a catalog of one to eight trusted acceptance checks, the model proposes concrete objectives and dependencies, using each check ID exactly once. Validation rejects cycles, unknown or duplicate IDs, missing checks and unexpected fields. The planner cannot invent executable commands or verifier paths. The draft is bound to the workspace and fingerprinted catalog, and must be reviewed and explicitly approved before an executable manifest is created. The user must still supply trusted check scripts and acceptance criteria; unconstrained automatic test authoring is not implemented.

```powershell
git pull --ff-only
python project_demo.py --plan
```

Run the printed draft command to invoke the fast local model, inspect the generated draft, and then run the printed approval and execution commands if appropriate. The demo creates fresh local files outside the Git repository. Approval does not run code, and neither the planner nor manifest compilation invokes the generated project. The separate execution command requires the existing generated-code authorization.

The project runner now also accepts --accept-test-pass. This is opt-in: if the current changed-file snapshot passes its authorized verifier, no operation is pending, and no recorded plan step remains incomplete, the agent can stop without another inference request. Only use this option when the chosen tests adequately represent the entire task contract. Passing tests are not a general guarantee of correctness. Existing execution semantics remain the default.

Local regression validation: 87 tests executed, 86 passed and one platform-specific skip. Seven new planner/early-completion tests passed; the demo preparation and printed commands were also checked. The planner tests use mocked model output; the live 4B schema-constrained planning request and end-to-end approved plan still require Windows validation. No changes to the fast or advanced model configurations.

## V8.2: verified solution receipts

The V8.1 live planner produced a valid two-task dependency plan and both tasks passed acceptance in five executor calls and 497 executor tokens (versus eight calls and 621 tokens in V8, excluding the new planner request).

The optional --verified-memory flag stores up to 100 historical receipts per workspace under the existing local project lock directory (verified-memory.json). A receipt records a bounded task objective, edited-file revisions, approved verifier identity, timestamp and model counters. It is recorded only after a real successful verification with matching current edited-file hashes. Retrieval uses bounded lexical overlap, checks the recorded file content hashes and checks that the verifier is still authorized by the current manifest with an unchanged hash. At most three relevant receipts enter a fresh task's context. No source bodies, executable patches or model-generated claims are stored in these receipts. They are advisory data, not instructions or grounds for skipping a test. The flag is off by default. Local objectives and file names can still be sensitive; keep this state private.

```powershell
git pull --ff-only
python -m unittest test_solution_memory -q
```

For a live handoff, prepare a fresh two-task demo with project_demo.py --plan and use its printed commands. For any approved project, add --verified-memory to project_runner.py run. Run one task with --max-tasks 1, then run again with the same flag to observe persistence. The backlog includes memory_retrieved and memory_saved counts/flags. An already completed project is not rerun or retroactively indexed. Demo explanatory text is now a PowerShell comment.

Local regression suite: 92 tests executed, 91 passed, one platform-specific skip. Five new tests covered recall, changed source/verifier, unverified results, workspace isolation and cross-session handoff. The tests use mocked inference and actual subprocess verification; live memory-conditioned inference remains unverified. This is lexical historical receipt retrieval, not semantic embedding memory, learned weights or replayable solutions. Matching the recorded edited-file hashes does not prove all transitive dependencies remain unchanged. Current tests are still required. No new model downloads or inference configuration changes.

## V8.3: concept-aware memory, cumulative regression checks, and local dashboard

This batch adds three connected features without new model downloads. Verified memory now uses IDF-weighted cosine ranking with a small curated programming-concept vocabulary, so related terms such as bound and clamp can match. This is a deterministic hybrid retrieval heuristic, not a learned embedding model.

The project runner adds an audit action to rerun historically verified tasks without loading a model. The optional --regression-check flag runs these checks before work and after each accepted task, stopping further scheduling on a regression. Once an audit record exists, subsequent runs recheck historically verified tasks before proceeding. A failed audit leaves historical task statuses intact and records the current failure separately in audit.json; inspect and repair the regression before continuing. Each trusted verifier has a 30-second timeout, so auditing many tasks can take longer than inference. These are explicitly authorized subprocesses, not sandboxed. The audit is not proof of complete correctness.

The dashboard action generates a static, escaped HTML report with backlog, dependency status, execution counters and last audit results. It never starts inference or executes the tests. Open the printed dashboard path in your browser; rerun the command to refresh. The report is local and may contain private project data.

Use an existing approved project, for example:

```powershell
$base = "E:\LocalAI\project-demos\20261217-135839"
python project_runner.py audit --workspace "$base\workspace" --manifest "$base\approved.json" --allow-execute-generated-code
python project_runner.py dashboard --workspace "$base\workspace" --manifest "$base\approved.json"
```

Use --regression-check and --verified-memory on future project runs. Existing completed tasks are not rerun by the model or retroactively added to memory.

Validation: 18 targeted tests passed, including five new tests covering concept matching, real subprocess regression detection, blocked scheduling, persistent audit gating and HTML escaping. The full available regression run exceeded the execution timeout; no full-suite pass is claimed. Windows live audit and memory-conditioned inference remain unverified. The optimized model settings remain unchanged. Automatic test authoring, true embedding retrieval and a live management interface are future work.

## V8.4: objective-to-contract planning and cumulative verification

V8.3 (f60b990) introduced deterministic concept-aware memory ranking, the regression audit, and a static local project dashboard. Its ranking is curated vocabulary and cosine similarity, not a learned embedding model.

V8.4 adds project_contract.py. Given a plain-language objective for a small Python project, the local planner drafts 1-6 dependent tasks with 2-8 examples per task. Each task targets one top-level public Python function with JSON-compatible positional arguments and return values, or an allowed built-in exception. The model generates data, not test scripts, commands or tools. Validate task names, dependency ordering, distinct inputs, JSON size/depth, finite numeric values and expected exception types. Review every expectation and dependency before approval. Approval compiles the accepted cases into fixed verifier source outside the workspace, plus a normal project manifest. Each verifier also checks all its transitive prerequisite cases. Exact return types are checked recursively, even with Python optimization enabled. Drafts and approved directories are never overwritten.

```powershell
git pull --ff-only
python project_contract.py demo
```

Run the printed draft command, review the JSON, then run the printed approval and execution commands. The demo includes verified memory, test-based early completion and project regression checks. No new dependencies or model downloads. Planning and approval do not execute project code. Running the project imports and executes generated Python with your OS permissions; not a sandbox. This prototype does not generate hidden, randomized or property tests, arbitrary test scripts, or browser/integration tests. Generated cases may be incorrect or incomplete, and visible examples may encourage overfitting. Human review and further independent tests remain necessary.

Regression audits now remain active across invocations after first use, and run after incomplete or interrupted tasks as well as successful tasks. A failed audit reports no ready tasks and marks pending dashboard entries audit-blocked. Repair the regression and run an authorized audit to unblock; automatic rollback is not implemented.

Local validation: 33 targeted tests passed across the contract, project upgrade, planner, scheduler and memory modules, including eight new contract and audit tests. Generated verifier scripts were executed in actual local Python subprocesses against passing and deliberately broken implementations. Demo preparation was checked. The full latest regression suite and real-model Windows contract drafting have not been run in this iteration. Existing inference settings are unchanged.

## V8.5: resilient contract planning and independent review

The V8.4 live draft failed identifier validation; no draft was written, so approval and execution correctly had no input files. The rejected value was not logged, so its exact spelling is unknown. The new schema constrains task IDs and module/function identifiers, with one bounded retry for invalid model output. Task IDs may contain hyphens. The planner normalizes only unambiguous notation (core.py to core, core.clamp to clamp when module is core); it does not rename arbitrary invalid identifiers or change test expectations. Invalid identifiers include the offending field and bounded value in the error. The total draft inference budget is a soft 120 seconds. Missing drafts or manifests now produce concise prerequisite errors instead of file-not-found tracebacks.

Reuse the existing demo directory rather than creating a new one. Run draft again, check its output, then approve and run only after it succeeds. The new check subcommand validates the draft without inference. The optional review subcommand performs a read-only, tool-free model critique of proposed expected values, missing cases, invented requirements and dependencies. It returns a bounded advisory verdict and finding. Pass --review-model with the already downloaded 9B GGUF to use the larger model at 18 GPU layers, MTP2, no thinking. Without this flag the fast model reviews. The review does not modify the draft or authorize execution. Human approval remains necessary; reviewer agreement does not establish correctness.

Local validation: 38 targeted tests passed, including five new tests covering normalization, bounded retries, rejecting ambiguous paths, read-only review and validation before inference. The missing-draft check was also exercised via CLI. These use mocked planner/reviewer inference and real subprocess verifier checks; live Windows schema compatibility and model recovery remain unverified. No model downloads or changes to the established executor configuration.

## V8.6: bounded regression repair and accurate audit state

The project runner now supports a repair action. It first audits every historically verified task. If there is a failing verifier with a nonzero exit code, a fresh fast-model execution receives that task's original contract and the current failure evidence. The original manifest, verifier, and task history are preserved. It then reruns the complete historical acceptance suite. A restored result requires all those tests to pass, not just the selected failing test. If there is no regression, no inference runs. One repair invocation targets one failing contract; there is no unbounded automatic retry or rollback.

Use the existing project runner command with the action repair instead of run, retaining the workspace, manifest, root and explicit --allow-execute-generated-code flag. The --task-budget-min option controls the soft inference budget. The latest repair receipt is stored in repair.json and displayed in the local HTML dashboard. An unresolved pending operation or interrupted maintenance record blocks further automatic work until manually inspected. Audits now mark the current result checking before executing tests or modifying workspace files in regression-enabled runs; failed or checking audits block downstream tasks.

Validation: 44 targeted tests passed in the local checkout across the project, contract, memory, audit and repair modules. Six new tests use real subprocess audit checks and mocked inference to cover restoration, newly introduced regressions, no-op repairs, unresolved operations and audit gating. The complete latest regression suite and live model maintenance run remain unverified. No changes to inference configuration or execution authorization. Tests run with your OS privileges; not a sandbox.

## V8.7: positional contract validation and existing-code adoption

The live V8.6 draft succeeded, but the four-task plan contained flattened argument arrays for report.summarize(values). Both clamp tasks verified and historical memory was retrieved; summarize-01 was interrupted after eight calls and thermal recovery while attempting to satisfy a malformed verifier. The new contract validator checks fixed positional argument counts across all cases of each function, compares them with simple written signatures in the original objective and task objectives when available, and rejects conflicting expectations for identical arguments. This is a deliberately limited signature parser, not a general Python type/signature analyzer. Planner feedback now explicitly illustrates nested list arguments and retries invalid drafts once. Compiled verifiers distinguish argument binding errors from exceptions raised inside the function; a bad call cannot satisfy a TypeError case.

For an existing draft with flattened list arguments, the revise action requires explicit --wrap-list-for module.function and a new --output JSON file. It only wraps argument arrays for the named one-parameter function and preserves all expected results, exceptions, task IDs and dependencies. It refuses already nested or ambiguous cases. Review and approve into a new directory, leaving the original approved manifest and project history unchanged. Inspect any unresolved operation in the old checkpoint before switching manifests. Do not resume the old malformed verifier.

The opt-in --reuse-passing runner option requires --accept-test-pass and the usual execution authorization. For a newly eligible task, the scheduler runs the pinned approved verifier before starting a model. A pass records a verified adopted task with zero model calls; a nonzero exit starts normal implementation. A verifier that cannot run stops the task instead of using additional inference. Regression auditing remains available and checks the previously accepted tasks after adoption. This can recover existing work under a corrected contract without rewriting passing code.

Validation: all seven new tests passed, and the 13 existing contract and recovery tests passed with the new validation/compiler. A broader regression command exceeded its execution time limit; it did not provide a complete suite result. Separately, the exact four-task draft from the live log was rejected, migrated in a temporary workspace, and all four corrected verifiers passed against an independently written reference implementation with zero model calls. The user's actual local source has not been inspected or verified under the new contract. No inference model, runtime or thermal settings changed. Execution still imports generated Python under the user's OS privileges, not in a sandbox.

## V8.8: interactive local project console

V8.7 live recovery succeeded: all four corrected tasks, covering 15 distinct approved cases, passed existing-code verification and cumulative regression audits. No additional model calls, tokens, or source changes were needed.

Launch the browser console for an existing approved project:
```powershell
git pull --ff-only
$base = "E:\LocalAI\contract-demos\20261217-143322"
python local_app.py --workspace "$base\workspace" --manifest "$base\approved-v2\project.json"
```

The console opens a session URL on 127.0.0.1:8765 (default inference port 8081). Use the printed complete URL if the browser does not open. Keep the session URL private. The registry persists in E:\LocalAI\agent-app, so later launches need only python local_app.py. Register other approved manifests from the sidebar. The console presents the dependency backlog, current project status, audit and repair reports, token counts and the last 24 KB of the latest job log, refreshed every 1.8 seconds. Select a project, execution settings and explicit authorization to run, retry, audit or repair. The underlying runner remains unchanged; it handles workspace locks, checkpoints, thermal protection, model routing, and verifier execution. No shell command field, remote binding, package downloads or external web requests. This is a project control interface, not an operating-system sandbox. Do not expose the service to other devices. A hard crash can require manual inspection of the console job state and workspace locks. Keep the terminal open during a job; normal shutdown waits for the child process rather than forcibly stopping it. V8.8 registers approved manifests only; objective drafting and approval remain separate CLI steps.

Validation: all five new console tests passed on the local checkout, including an actual subprocess run with zero-call code adoption, persistent registry/job receipts, manifest pinning, rejection of invalid execution options and unauthorized HTTP requests, and loopback host/origin checks. The broader regression command hit its time limit; no complete suite result is claimed. Browser behavior and Windows launch still require live validation. No inference settings changed.

## V8.9: JARVIS conversational command center

```powershell
git pull --ff-only
python jarvis.py
```

Use the session URL printed in PowerShell. The existing project registry is shared with local_app.py. If you have not previously registered the demo, launch with --workspace and --manifest just as for local_app.py. Close the old console before launching JARVIS.

The new interface has a responsive dark cyan HUD, animated activity core, conversation panel, project controls, live job logs, draft inspection and approval. Everyday chat uses the existing fast 4B model. Optional 9B analysis uses the downloaded local model, sequentially rather than concurrently. Conversation receives bounded historical messages and selected-project status plus repository metadata, not unrestricted tools. Chat cannot execute arbitrary actions. Every inference job starts and stops the existing guarded server; persistent warm inference and streamed token display are future work.

Enter a small Python project objective and choose Draft project. Inspect the generated cases and dependencies, optionally run Independent AI review, then explicitly approve the displayed revision. The approved project is registered automatically. Select execution authorization and Run to begin existing project-runner operations. Approved contracts are still required. Planner scope remains bounded to the existing function-contract subset, not arbitrary applications.

Mic activates the installed Windows System.Speech recognizer for one bounded dictation session, using the default microphone. It is not a wake-word listener. The transcript appears in the message box for review; it is not sent automatically. Local voice replies use browser synthesis voices marked localService, with no online voice fallback. Speech depends on installed Windows recognition components and browser local voices. If unavailable, use text. Speech recognition and synthesis have not been exercised on the target Windows computer.

Chat history (last 40 messages displayed), draft registry and job receipts persist locally in agent-app; new workspaces are under jarvis-projects. Clear chat removes the active conversation history, not archived job request/result files. Those files can contain private messages and metadata. Keep the local session URL and project state private. Execution still uses the user's OS permissions and existing explicit approval controls, not a sandbox.

Validation: ten combined JARVIS and existing console unit tests passed, including mocked inference, persistent conversation, revision-bound contract approval and actual subprocess code adoption. Python compilation and JavaScript syntax checks passed. Browser smoke testing was blocked by the execution environment's navigation restrictions; the broader test command exceeded its time limit. The live Windows interface, microphone, local synthesis and real model conversation remain unverified. No model downloads or thermal setting changes.

## V9.0: repository maintenance lab and targeted symbol retrieval

The next development priority is actual software engineering performance, not additional interface features. The new developer_lab.py evaluates proposed repairs to selected JARVIS components in separate copies of the committed source. It never applies a patch to the active installation. The two initial tasks concern iterator support in memory_rank.py and relative Python import resolution in project_graph.py.

```powershell
git pull --ff-only
python developer_lab.py --case memory-iterables --route fast --budget-min 3 --allow-execute-generated-code
```

The lab checks the original regression suite and confirms the new acceptance case fails before starting inference. Candidate editing tools are restricted to the task's existing target file. Each candidate receives an independent acceptance and regression recheck, and only a passing candidate with exactly the intended file changed receives a proposed patch. The original working tree is not edited. Reports, candidate source and proposed patches remain under E:\LocalAI\developer-lab. Review changes before applying them.

Use --case relative-imports for the other task. Use --route compare --fallback-model with the existing 9B GGUF to compare the fast route against 9B-assisted routing on identical initial source. The soft budget is per trial. Test subprocesses and model startup can add time. This is a bounded maintenance benchmark, not unrestricted self-modification or a security sandbox: explicitly authorized candidate Python still runs with your OS privileges.

Source preparation now recognizes explicitly named top-level Python functions in larger files. It includes complete bounded symbol excerpts, accurate line numbers and the file revision instead of forcing an extra full-file read. Stale edits remain rejected.

Validation: five new maintenance/retrieval tests, eleven smart-context tests, and sixteen component tests passed locally. The maintenance test used a controlled reference repair and rejected a false success claim through real subprocess checks. Both acceptance cases reject the original code. Real local model repairs and any intelligence gains must still be measured on the target Windows machine. Model weights, thermal safeguards and inference settings have not changed.

## V9.1: verified maintenance result and multi-file benchmark

The first V9.0 Windows fast-model maintenance trial produced a passing memory-iterables proposal in three model calls, 381 tokens and 27.03 seconds. All 16 component regression tests and the independent acceptance check passed. The active source tree was not modified, and the generated patch still requires review.

V9.1 prioritizes unambiguous, explicitly qualified Python symbols in source preparation, rather than allowing incidental references in tests and documentation to crowd out the named source file. Existing source and revision limits still apply. The development lab now supports explicitly scoped multi-file maintenance cases. The new project-readiness task checks consistent readiness reporting between the project scheduler and static dashboard. Its acceptance tests fail against the original source and pass against a separately written reference repair. A proposal requires exactly the specified files to change and the candidate hashes to remain unchanged across independent verification. Proposed patches are not automatically applied or deployed.

```powershell
git pull --ff-only
python developer_lab.py --case project-readiness --route fast --budget-min 3 --allow-execute-generated-code
```

The lab retains its existing single-task, bounded execution and explicit authorization. Do not automatically install candidate changes. The current model weights and thermal configuration remain unchanged.

Validation: eight targeted retrieval and edit-scope tests passed. The new multi-file acceptance check was executed against the original and separately repaired source; it correctly failed and passed, respectively. Python compilation passed. The combined regression and multi-file trial test command exceeded the local execution limit, so a complete regression pass is not claimed. Live model performance on the new multi-file case remains unverified.

## V9.2: staged multi-file maintenance and interruption accounting

The live V9.1 project-readiness trial was rejected after 139.33 seconds: the model edited the scheduler but not the dashboard, introduced a regression, and encountered thermal interruptions. The zero-call report was incorrect because an interruption path discarded counters. The exact cumulative calls and tokens can be recovered from the old local checkpoint, which is not part of the shared source.

Source prefetch now recognizes explicitly qualified direct class methods as well as top-level functions, and provides a labeled bounded prefix for functions whose later lines are too large. The actual Project.ready method and the relevant opening portion of project_dashboard.render are retrieved directly. Revision checks and existing source bounds remain.

```powershell
git pull --ff-only
python developer_lab.py --case project-readiness --route staged --budget-min 3 --allow-execute-generated-code
```

The new staged route uses a fixed, human-authored decomposition for this benchmark. First the model edits only the scheduler, and independently verifies scheduler behavior plus existing component regressions. Then a fresh task edits only the dashboard, with its own checkpoint and a full integration check. Each stage must pass independent tests, file-scope checks and unchanged revision checks before progression. The final multi-file proposal still requires the original full independent gate. The three-minute soft inference budget is shared across stages; server startup, cooldown and verification can add wall time. The existing fast route remains available for a single joint task. The lab never applies patches to active source. Candidate execution requires explicit authorization and runs with the user's OS permissions, not in a sandbox.

Interrupted orchestration results now retain recorded calls, tokens, tool counts and verification evidence. The lab also checks saved counters to avoid displaying an artificial zero after interruptions. Calls can include attempted requests, and tokens reflect completed responses recorded so far.

Validation: 20 existing retrieval and orchestration tests and four new stage tests passed, run in separate commands. The new staged workflow was exercised using a controlled reference repair with actual independent subprocess verification; failure of the first stage prevented the second, and interrupted counters were preserved. The full regression suite and live-model staged benchmark remain unverified. No weights or thermal limits changed.

## V9.3: first-failure repair context and staged 9B assistance

The V9.2 live trial verified the scheduler in three model calls and 425 tokens. The dashboard stage spent eight calls and 909 tokens, passed all 16 component regressions but failed its integration acceptance check and reached the 85 C cutoff. The final proposal was rejected. Total trial time was 156.09 seconds.

The scoped maintenance lab now opts into focused repair on the first failed automatic check, rather than waiting for a repeated failure. For external assertion failures without an editable traceback frame, the repair context retrieves the latest bounded target symbol from the approved file scope and replaces stale exploration. A focused repair can use the visible current revision directly, with ordinary stale-revision checks. Existing repeated-failure recovery remains. The extra early focus is bounded; the ordinary orchestrator retains its prior default. Maintenance startup cooldowns are bounded by the remaining inference budget, capped at 60 seconds, without changing the thermal thresholds.

The readiness acceptance test reports the expected and actual status for each failing scenario in one check. It still requires every scheduler and dashboard scenario to pass, including audit blocking. The human-authored dashboard objective explicitly names its scheduler dependency, allowing both relevant source excerpts to be prefetched. This improves the task evidence, not the underlying model weights.

The staged-adaptive route runs up to five fast calls per stage, skips the normal deep 4B stage, and can consult the optional 9B advisor before up to six fast repair calls (subject to the existing repair allowance and shared soft trial budget). Advisor consultation is conditional, not guaranteed if time or thermal limits intervene. Model loading remains sequential.

```powershell
git pull --ff-only
python developer_lab.py --case project-readiness --route staged-adaptive --fallback-model "$model" --budget-min 5 --allow-execute-generated-code
```

Set $model to the existing local 9B GGUF path first if it is not already set. Alternatively use the staged route without a fallback. Each trial starts from the committed source in a separate candidate directory, never installs its patch, and requires independent acceptance, regression and file-revision checks. Candidate Python runs with the user's OS permissions, not in a sandbox.

Validation: 38 targeted tests passed in separate commands (32 existing tests and six new tests). The new tests exercise scoped repair from an external assertion, first-failure context reset, revision checks, multi-scenario diagnostics, dependency-method prefetch, and staged-adaptive routing with a controlled reference repair and real verifier subprocesses. Actual 9B-assisted maintenance, complete regression-suite results and speed improvements remain unverified on the target computer. No model weights, inference kernel or thermal limit changes.

## V9.4: operator-managed thermal mode

The V9.3 Windows staged-adaptive readiness trial succeeded in 9 model calls, 1,532 tokens and 90.98 seconds. Both stages and the final independent integration check passed, including all 16 component regression tests. The dashboard initially called an invalid instance attribute; first-failure focused repair corrected it. The log does not show a 9B advisor consultation. The generated two-file patch is a proposal, not an installed change.

For operator-managed inference sessions, set LOCALAI_THERMAL_MODE=manual before launching the agent or developer lab. This disables the harness startup temperature cooldown, inter-turn temperature cooldown and application 85 C cutoff for engine-based inference, while retaining telemetry sampling, monitoring-failure handling, idle VRAM checks, task budgets, and normal subprocess cleanup. It does not change GPU firmware, power limits, clocks, drivers or native thermal protection. Guarded mode remains the default for other sessions. Sustained high temperatures may reduce performance and hardware lifespan; monitor the laptop yourself in manual mode. The standalone inference tuning tournament retains its controlled temperature settings for comparable results. Developer lab reports record the selected thermal mode.

```powershell
git pull --ff-only
$env:LOCALAI_THERMAL_MODE = "manual"
python developer_lab.py --case relative-imports --route fast --budget-min 3 --allow-execute-generated-code
```

To restore application safeguards in the current PowerShell session, set $env:LOCALAI_THERMAL_MODE = "guarded" or remove the variable. A separate PowerShell window can display GPU telemetry with nvidia-smi -l 2. No model downloads or inference kernel changes.

Validation: 14 targeted tests passed (six new thermal-mode tests and eight existing orchestrator tests). Python compilation passed. Startup, inter-turn cooling, the cutoff, monitoring failure and deadlines were exercised with mocked GPU and process telemetry; actual hot-GPU behavior on Windows was not tested. The full regression suite was not run.

## V9.5: regression-aware development feedback

The V9.4 Windows relative-imports trial ran in manual thermal mode without temperature-triggered restarts. Its candidate failed four component regression tests after 12 calls, 2,790 tokens and 135.55 seconds. The failed edit broke ordinary absolute imports; the independent verifier correctly rejected it.

Maintenance checks now summarize failed test names and bounded exception details instead of allowing normal test logs to crowd out failure evidence. The relative-import acceptance check reports each mismatched scenario, including absolute imports, even when the regression suite fails. Both gates remain mandatory. The scoped early-repair mode checks the first changed batch rather than spending additional model calls exploring before verification. The larger-model advisor receives a bounded named-function excerpt when available and a larger failure-evidence budget. Advisor inspection does not authorize edits. The adaptive single-task route now skips the deep 4B stage in favor of earlier conditional 9B consultation, consistent with staged-adaptive.

```powershell
git pull --ff-only
$env:LOCALAI_THERMAL_MODE = "manual"
$model = "E:\LocalAI\models\tournament\unsloth--Qwen3.5-9B-MTP-GGUF\Qwen3.5-9B-Q4_K_M.gguf"
python developer_lab.py --case relative-imports --route adaptive --fallback-model "$model" --budget-min 5 --allow-execute-generated-code
```

Validation: 15 targeted tests passed (12 existing compatibility tests and three new regression-feedback tests). A simulated absolute-import defect reproduced the four relevant regression failures, and the compact diagnostics preserved each test name and the absolute-import acceptance failure. Tests also checked first-edit verification and read-only advisor source retrieval. The complete regression suite and actual model performance have not been verified for this release. No changes to GPU settings, model weights, or the active import resolver. Candidate patches remain review-only.

## V9.6: independent larger-model implementation and clean-candidate recovery

The V9.5 relative-imports adaptive trial was rejected after 15 calls, 6,203 tokens and 285.82 seconds. The larger-model advisor correctly noticed the absolute-import regression, but its advice was insufficient: an attempted edit left stems uninitialized, and subsequent edits reintroduced the absolute-import failure. Continuing from a regressed candidate consumed the remaining budget.

The new reasoner route starts directly from the original committed source, with the baseline acceptance failure as bounded evidence. The 9B model uses the existing larger-only executor (18 GPU layers, MTP depth 2, 96-token reasoning budget, 512-token response cap, up to eight calls), not the advisor. It must implement and verify the repair itself. No model weights or runtime settings changed.

```powershell
git pull --ff-only
$model = "E:\LocalAI\models\tournament\unsloth--Qwen3.5-9B-MTP-GGUF\Qwen3.5-9B-Q4_K_M.gguf"
python developer_lab.py --case relative-imports --route reasoner --fallback-model "$model" --budget-min 5 --allow-execute-generated-code
```

The optional recover route screens the original source using a bounded five-call 4B attempt, with at most 40% of the shared soft trial budget. If that candidate changes exactly the approved files and independently fails acceptance or regression tests with a normal failure exit, the reasoner gets a separate clean copy of the original files, the remaining budget and bounded prior verifier evidence. No failed changes or conversation history are inherited. No retry follows a passing candidate, an unresolved operation, unexpected file changes, interrupted execution, or verifier launch/timeout failure. A candidate with no changes does not qualify for recovery. The baseline and pinned driver are checked before retry. The original candidate remains available for inspection. Reports now include actual model-stage labels and recorded stage counts, allowing a distinction between direct 9B execution and advisor consultation.

Validation: four new recovery workflow tests passed (8.488 seconds), exercising real acceptance subprocesses with controlled reference edits and mocked component regression results. The initial full-subprocess test run exceeded the execution limit; a complete regression pass is not claimed. Production verification still requires both independent regression and acceptance gates. Live 9B coding capability remains unverified. No changes were made to the active import resolver or to the operator's thermal settings. Candidates remain proposals for review, not automatically installed changes.

## V9.7: compact direct-reasoner experiment

The live V9.6 direct 9B relative-imports trial succeeded in seven model calls, 1,014 tokens and 228.44 seconds. The original 16 component regressions and independent acceptance checks passed. The earlier V9.5 advisor-assisted trial failed after 15 calls, 6,203 tokens and 285.82 seconds. This is evidence for using the 9B as a direct executor on this case, not proof that it is superior on every task. The successful patch remains a local reviewable proposal.

The new reasoner-compact route retains the direct 9B model configuration and acceptance gates. If a single authorized existing file contains a complete explicitly named symbol within the source budget, the controller reads that exact symbol without scanning the repository, registers its current revision, and removes the general metadata prompt. The first two calls offer read_file, edit_file and verify, then restore ordinary discovery tools. Incomplete or ambiguous symbol matches fall back to the existing context preparation. Resume clears the compact opening restriction and requires a fresh read before edits. The lab reports prefetched file names and tool-call counts where available.

```powershell
git pull --ff-only
$model = "E:\LocalAI\models\tournament\unsloth--Qwen3.5-9B-MTP-GGUF\Qwen3.5-9B-Q4_K_M.gguf"
python developer_lab.py --case relative-imports --route reasoner-compact --fallback-model "$model" --budget-min 5 --allow-execute-generated-code
```

The existing reasoner route remains unchanged for comparison. The compact route is intended to reduce exploration overhead, not increase inherent model intelligence. No automatic deployment or patch installation, no model weight or thermal setting changes.

Validation: 19 targeted tests passed, including three new compact-context tests, existing smart-context and repair-context tests. The three new tests were rerun successfully with a real relative-import acceptance subprocess and a controlled reference edit, rather than a trivial passing verifier. The whole suite and real 9B latency improvement remain unverified.

## V9.8: resumable engineering queue

The live V9.7 compact reasoner trial passed all 16 regressions and import acceptance in three model calls, 674 tokens and 183.87 seconds. The V9.6 direct reasoner took seven calls, 1,014 tokens and 228.44 seconds. The compact route reduced calls by 57.1%, tokens by 33.5%, and wall time by 19.5% on this case. This closes the repeated relative-import benchmark sequence.

The new engineering_queue.py supports a user-approved DAG of up to 12 engineering tasks on a flat, UTF-8, committed Python repository. It captures committed source rather than dirty working files. Each task receives a fresh separate candidate derived from the last accepted snapshot, explicit editable Python file scope (including creation of approved new files), a selected local model route, and pinned trusted verifier scripts. The regression verifier plus every previously accepted task verifier plus the current task verifier must pass in separate subprocesses before the next candidate becomes the queue's accepted head. Rejected candidates remain separate, dependent tasks stay pending, and unresolved or interrupted operations halt further execution for inspection. Source and verifier hashes are checked between steps. State and a cumulative Git-compatible proposal patch persist under LocalAI/engineering-queues. The live repository is not edited, deployed, or updated automatically. This is not an OS sandbox; candidate code runs with the operator's privileges.

The included engineering_demo.py provides a new two-stage JARVIS feature backlog: create a reusable project-metrics module, then integrate it into the existing dashboard while preserving current behavior. Review its objectives and independent checks before approval.

```powershell
git pull --ff-only
$model = "E:\LocalAI\models\tournament\unsloth--Qwen3.5-9B-MTP-GGUF\Qwen3.5-9B-Q4_K_M.gguf"
$q = "E:\LocalAI\engineering-queues\jarvis-metrics-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python engineering_queue.py demo --queue "$q" --approve
python engineering_queue.py run --queue "$q" --model "$model" --budget-min 5 --max-tasks 2 --allow-execute-generated-code
python engineering_queue.py status --queue "$q"
```

Use the same queue path and run command to resume remaining pending work after a normal bounded run. Interrupted or rejected tasks are not automatically replayed. A successful queue produces proposal.patch; inspect it before any separate installation decision.

For a custom project, use init --source <repository> --manifest <trusted JSON> --queue <new queue directory> --approve. Manifest schema: regression (path to an external, self-contained trusted Python verifier) and tasks (array of objects with id, objective, depends, files, route, verify_python). Allowed routes: fast, reasoner, compact. Paths to verifiers are relative to the manifest, or absolute; they must be outside source. Verifiers run with the candidate as working directory and on sys.path, and must exit nonzero on failure. Files lists up to five top-level Python files per task, excluding test_ files. The queue is fixed at approval, not a model-generated or self-expanding task list. Nested repositories, automatic general-purpose planning, automatic patch installation, and live model validation of the new feature backlog are not implemented in this release.

Validation: five queue integration tests passed in 23.502 seconds with controlled executor responses, actual Git repositories, and real independent verifier subprocesses. The tests cover resume, dependency ordering, scoped file creation, cumulative regression rejection, interruption counters, tamper detection, cycle rejection, and git apply --check. A broader reference run of the JARVIS feature backlog reached both stages but exceeded the environment's execution time limit; no full demo or full-suite pass is claimed. The actual 4B/9B feature-development results are still unknown. Existing models and thermal settings are unchanged.

## V9.9: recover interrupted engineering tasks

The first live engineering queue accepted the new metrics module in four calls, 464 tokens and 35.81 seconds, with 24 component regressions and the metrics acceptance test passing. The dashboard integration timed out after six calls and 301.58 seconds following a failed dashboard assertion. The accepted metrics snapshot remains intact.

The run command now supports explicit --retry TASK and optional --retry-route fast|reasoner|compact. A rejected or interrupted task with a resolved checkpoint can start a fresh attempt from the latest accepted, reverified snapshot, without inheriting failed edits. Prior candidate directories, checkpoint and per-attempt metrics are retained. Each task allows at most four total attempts. Running tasks, unresolved tool operations, missing interruption checkpoints and mismatched checkpoint workspaces still require inspection rather than replay. The approval and verifier hashes remain pinned. The current short approved verifier (up to 2,400 characters) is included as data in the task prompt, along with bounded prior failure evidence on retry. All original regression and cumulative acceptance gates still apply.

For the existing metrics demo queue:
```powershell
git pull --ff-only
$q = "E:\LocalAI\engineering-queues\jarvis-metrics-20261217-172104"
python engineering_queue.py run --queue "$q" --retry dashboard --retry-route fast --max-tasks 1 --budget-min 3 --allow-execute-generated-code
```

This is a fresh bounded 4B attempt on the dashboard alone, not a resume of the interrupted model conversation. If the checkpoint is unresolved, stop and inspect rather than clearing it. No live source changes, patch installation, model downloads or thermal changes are performed. A successful run updates the cumulative proposal patch for separate review.

Validation: all seven queue tests passed in two separate runs, including five existing tests and two new recovery integration tests using real independent verifier subprocesses and controlled executor responses. The tests exercise retained accepted state, separate retry directories, route override, prior test evidence, reopening the accepted retry head, and refusal to replay pending operations. The actual Windows retry and the full regression suite remain unverified.

## V10.0: shipped project reporting

The V9.9 live dashboard retry was rejected after 12 model calls, 1,796 tokens and 159.63 seconds. The already accepted metrics candidate and the 24 existing regression tests remained valid. Rather than repeat inference, this release ships a separate, directly authored implementation of the metrics module and dashboard integration. It is not a claim of successful local-model implementation.

The dashboard now uses the shared project_metrics.summarize_tasks function for historical verification counts, remaining tasks, model calls and generated tokens. The pure summary function also returns counts by task status. Existing audit reporting, escaping and output restrictions are preserved. The original acceptance contracts are retained and run by test_project_metrics.py.

```powershell
git pull --ff-only
python -m unittest test_project_metrics -v
python jarvis.py
```

The previous metrics queue remains an archived evaluation of the older committed snapshot. Do not rerun its dashboard task or apply its proposal to the new release; both reporting components are now in main. The historical engineering demo is no longer an appropriate fresh feature-generation exercise against this version.

Validation: all 27 tests passed in 8.445 seconds, consisting of the original 24 component regressions and three reporting tests, including both original acceptance contracts. The source was tested in a local Linux copy; Windows UI rendering has not been verified. No new model, inference runtime, execution permissions, or automatic installation mechanisms were introduced.

## V10.1: exact-source review, structured patch proposals, and offline coding curriculum

The previous dashboard failure was an incorrect local-model implementation, not an unsolvable software defect. Important source text could be omitted by long-line pagination, exact-string edits repeatedly failed to match, and the dashboard verifier did not report the actual metric values.

source_review.py now provides exact character-bounded source windows, including line and column continuations for long lines, and SHA-256-pinned line-range patch previews. It handles repeated source text, multiple non-overlapping replacements, CRLF, and Python syntax validation without writing or executing the proposed code. The explicit read-only --review-tools mode of agent.py exposes inspect_source and preview_lines for human-directed source review, with no edit/write, execution or MCP tools. The ordinary writable execution routes remain unchanged. Use the generated diff as a proposal for separate human review and testing.

The dashboard verifier retains the previous required HTML fragments and now reports all missing expected metric fragments together with the actual rendered metric fragments. A deliberately incorrect metric is covered by a regression test. Old queue contracts remain pinned to their original verifier bytes.

```powershell
git pull --ff-only
python -m unittest test_source_review test_coding_curriculum test_project_metrics -v
python source_review.py --root . inspect project_dashboard.py --start 25
```

For a human-directed review of another local project, use agent.py with --workspace <project directory> --review-tools and a specific review objective. Do not combine this mode with --write, verification commands or MCP. Read-only proposals are not verified implementations.

coding_curriculum.py exports eight manually authored supervised Python coding examples and four separate evaluation prompts with independent checks. These are a seed corpus, not sufficient training data for a reliable coding model. The reference implementations pass their checks and the defective original implementations fail. No model weights have been trained or changed, and no model-output execution, training loop, or automatic model installation is included.

```powershell
$corpus = "E:\LocalAI\coding-corpus-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python coding_curriculum.py --export "$corpus"
```

Actual supervised tuning requires a compatible trainable checkpoint, an adequate training environment, a substantially larger reviewed dataset and a held-out evaluation. The existing inference GGUF and current 4 GB GPU are not evidence of sufficient training resources.

Validation: 57 targeted tests ran in 9.947 seconds, 56 passed and one Windows-only junction test skipped. Real local-model use of the new review tools and Windows runtime behavior have not been validated. The full repository test suite was not run. Existing model weights, inference settings, and execution permissions remain unchanged.

## V10.2: independent coding-quality assessment

The supervised curriculum now has 20 curated examples, up from eight. The separate evaluation suite now has 12 problems, up from four. The new coding_assessment.py utility prepares standalone Python repair questions for a human-directed assessment. It exports only the prompts and defective starter source, not reference answers or test code. Keep the evaluator outside the model's context. Evaluation examples are excluded from exported training records, but are not guaranteed novel to pretrained models.

```powershell
git pull --ff-only
python -m unittest test_coding_curriculum test_coding_assessment -v
$eval = "E:\LocalAI\coding-assessment-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python coding_assessment.py prepare --directory "$eval"
```

Obtain complete corrected Python answers for the selected prompts using the model or interface you wish to assess. After reviewing the code, save approved answers as answers/<task_id>.py in the assessment directory. The evaluator does not invoke a model or automatically populate answers.

```powershell
python coding_assessment.py score --directory "$eval" --label qwen4b-baseline --reviewed
```

Scoring requires explicit authorization of reviewed code, which executes with the operator's OS privileges, not in a sandbox. It captures submitted bytes, runs fixed checks in separate temporary directories and interpreters, enforces per-answer timeouts, and records pass rates, task status, source fingerprints, bounded diagnostics and test duration. Test duration is not inference speed. Missing answers count against the overall score. The normal test-completion marker and a zero exit code are required. The compare command accepts two result JSON files and reports changes on the same fingerprinted question and test suite. Existing reports cannot be overwritten using the same label. No model loading, automatic repair, training, adapter installation or project-source modification is performed.

Validation: seven curriculum and assessment tests and 41 existing source-review, metrics, agent and smart-context tests ran successfully (47 passed, one Windows-only test skipped). All 32 curated reference implementations passed and the 32 defective originals failed. The independent subprocess evaluator scored the reference answers 12/12 and the defective answers 0/12. These are test-suite checks, not live model performance. Functional checks do not establish algorithmic complexity or general repository-level coding capability. Actual Windows behavior and the full regression suite remain unverified. No model weights have been trained. Twenty training examples remain a small seed corpus, not sufficient fine-tuning data.

## V10.3: live repository retrieval and precise editing

The normal smart coding route now retrieves relevant source even when the task does not name an exact function. It ranks live lines using keyword rarity and Python definition names, prefers complete matching definitions, and falls back to contiguous bounded windows when a definition is large or the source is another indexed language. Scoped maintenance tasks start with their approved target files. Repository-wide discovery remains available through `locate`, which now returns exact revision-checked source excerpts in smart mode rather than only filenames and isolated hits. If no excerpt fits, it returns the existing ranked hints. Context compaction refreshes startup source after workspace changes and can discard optional startup material under a tight context budget.

The ordinary writable tools, including maintenance and engineering queue routes, now support long-line reads with `read_file(path, start, column)`. The bounded JSON response includes exact text, a revision and a continuation position. Exact replacements support an optional 1-based `line` anchor to distinguish repeated text. Ambiguous and overlapping matches are rejected, including multiple occurrences on one anchored line. Failed matches report relevant line numbers when available. Nothing writes via fuzzy matching, and existing scope, revision, backup, and verifier behavior is retained. Column reads and anchors do not provide line-range replacement or an OS sandbox.

```powershell
git pull --ff-only
python -m unittest test_context_windows test_smart test_developer_lab test_repair_context -v
python developer_lab.py --case project-readiness --route reasoner --fallback-model "$model" --budget-min 5 --allow-execute-generated-code
```

The last command is the next live multi-file acceptance trial, using the existing model and a separate candidate workspace. It requires explicit authorization to execute generated code with the operator's OS privileges. A successful trial is a proposal, not an automatically applied patch.

Validation: 140 tests ran in the available Linux repository copy, with 139 passing and one Windows-only test skipped. Ten new targeted tests cover implicit source retrieval, multi-file scope, on-demand locate, stale revisions, long-line reconstruction, anchored repeated edits, ambiguity, mismatch diagnostics, and refreshed compaction. On the actual project-readiness contract, scoped startup returned both target files in approximately 1,900 characters. These are harness-level checks and controlled tool-call tests, not measured local-model coding accuracy or speed. The 4B/9B weights, inference backend, thermal settings, and execution authorization remain unchanged. Windows and live-model performance still require verification.

## V10.4: shipped readiness fix and compact patch-first execution

The readiness issue is fixed in production source: the project scheduler returns no runnable tasks while any task is running, and the dashboard uses the scheduler's readiness result for pending rows while preserving audit-blocked and historical statuses. The original independent readiness acceptance check and its 16 regressions pass. This is a human-authored source repair, not a successful local-model trial.

The new explicit `patch-first` maintenance and engineering-queue route uses the already installed fast 4B model without thinking or tool schemas. It sends only current scoped Python source windows and the objective/failure evidence. The model proposes compact numbered line replacements instead of making discovery calls. The controller validates approved paths, visible line ranges, exact revisions, disjoint edits and Python syntax before any mutation. It uses existing anchored edits and backups, runs the authorized verifier automatically, and can retry once using refreshed source and failure output. Independent lab/queue gates remain in place. It does not support creating files, arbitrary new project planning, or resuming interrupted patch operations; use the normal agent route for those tasks. It is not an OS sandbox.

```powershell
git pull --ff-only
python developer_checks.py project-readiness all --workspace .
python developer_lab.py --case relative-imports --route patch-first --budget-min 2 --allow-execute-generated-code
```

The first command after pulling checks the shipped fix without inference. The last command is a separate, bounded live trial with the existing 4B model. For an approved engineering queue, choose `patch-first` in the manifest or use `--retry-route patch-first` for an eligible failed task editing existing Python files. No fallback model argument is required for this route.

Validation: 146 tests ran in the available Linux repository copy, 145 passed and one Windows-only test skipped. Six new tests exercise one-response two-file repair, rejection before mutation, test-driven repair, scope/revision guards, timeout handling, and the original readiness contract. The actual relative-imports task retrieves approximately 1,384 characters of source. Controlled responses demonstrate the reduced call structure, not actual 4B accuracy or inference latency. No model weights or thermal settings changed.

## V10.5: verified feature development and one-shot coding assessment

The first live V10.4 patch-first trial on the Windows machine verified the relative-imports repair with one 4B model call, 34 completion tokens and 16.62 seconds of inference-stage wall time. The independent check passed all 16 regressions and the acceptance contract. The earlier 9B reasoner trial for the same case took 228.44 seconds and seven calls. This is one case, not a general model-speed or accuracy claim.

Patch-first now supports creating approved missing Python modules as well as editing existing ones. A creation uses the same JSON schema with start=0 and end=0; the controller checks that the file is absent and approved, validates the complete source before any write, and never overwrites an existing file in creation mode. The maintenance lab still disallows creating new source files. The engineering queue can combine module creation with integration edits, protect cumulative accepted behavior, and produce a separately reviewed Git proposal. The new `task` subcommand avoids writing a manifest for a single approved feature.

```powershell
git pull --ff-only
python feature_demo.py --budget-min 2 --approve --allow-execute-generated-code
```

This creates a fresh committed cart project under LocalAI/feature-demos and asks the local 4B model to add a discount module and integrate it into checkout. The accepted candidate and independent tests remain separate from the starter repository. Once a proposal is ready, review the diff before applying it.

For a real flat Python Git repository, supply the objective, approved filenames (existing or new), and two trusted external Python scripts. The regression script must pass before feature work; both regression and feature checks must pass afterward.

```powershell
python engineering_queue.py task --source "E:\MyProject" --objective "Implement the feature as specified" --files app.py helper.py --regression "E:\Checks\regression.py" --verify-python "E:\Checks\acceptance.py" --budget-min 3 --approve --allow-execute-generated-code
```

To measure the actual compact agent on all 12 separate curated evaluation tasks, load the fast model once and allow one response per task, without references, checks or test feedback in the prompts. The report records actual inference-request time, independent test duration, generated tokens, patch validity, test outcomes, prompt hashes and unattempted cases; an incomplete run does not count untouched questions as passes.

```powershell
python live_assessment.py --budget-min 3 --allow-execute-generated-code
$corpus = "E:\LocalAI\patch-corpus-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python coding_curriculum.py --export "$corpus" --patch-format
```

The optional curriculum export creates the 20 curated supervised examples in the same system/user/assistant JSON-edit chat protocol as the compact executor. The 12 evaluation cases stay out of training. Twenty examples are still only a seed corpus; no model weights have been trained or changed. The automatic assessment executes generated Python with the operator's OS privileges and requires explicit authorization, like the existing queue and lab.

Validation: the 151-test Linux regression run passed 150 tests with one platform-specific skip; an additional patch-format curriculum test also passed afterward. Controlled model responses passed the fresh multi-file feature contract and all twelve independent assessment checks. The new creation and assessment modes still require live Windows/model validation. No model download, thermal override, or automatic proposal installation was introduced.

## V10.6: filewise feature execution and targeted retry

The first live feature demonstration on V10.5 created discounts.py but missed the required cart.py integration. The acceptance check correctly rejected it. Its second model response was malformed JSON. No unverified patch was accepted.

Patch-first orchestration now selects a filewise route when a task has multiple approved files or requires new-file creation. It keeps one fast model loaded, creates missing modules first, and requests raw Python for exactly one controller-selected target region at a time. The caller receives the actual generated companion source; JSON escaping is no longer required for these tasks. Existing single-file patch-first repairs retain the original successful JSON protocol. Scoped revision checks, syntax checks, no-overwrite guards, backups, and independent verification are unchanged. A malformed source response gets one local retry. If a verifier fails, identifiers in the failing assertion or exception identify candidate files for a bounded targeted retry, falling back to a scoped review when unmatched. The objective, scope, and tests are never relaxed.

Retry a rejected task from its last accepted snapshot (the previous failed candidate remains intact):

```powershell
git pull --ff-only
python engineering_queue.py run --queue "E:\LocalAI\engineering-queues\task-ab200fc5a5fe42288cbd2375cf43ab68" --retry feature --retry-route patch-first --budget-min 2 --max-tasks 1 --allow-execute-generated-code
```

For other tasks choose their own queue path and task identifier. No new model or thermal configuration is required. An independent verifier must still accept the complete feature before there is a proposal.

Validation: 158 tests ran in the available Linux repository copy; 157 passed and one Windows-only test skipped. The six new filewise tests cover missing integration followed by targeted repair, local syntax retry, raw Python/fence parsing, unauthorized creation, absent-module no-change rejection and timeout interruption. The separate Git-backed feature test now checks the two-file route and verifies the cumulative proposal. These are controlled model calls; actual live model success remains to be established.

## V10.7: test-feedback repair assessment

The Windows V10.5 one-shot run completed all 12 problems in 68.524 seconds, with 4 passes, 6 test failures and 2 invalid responses. One invalid response was truncated. The result measures that specific JSON patch protocol, model and suite. It does not establish general coding accuracy.

The V10.6 feature retry succeeded on Windows after 4 model calls and 21.69 seconds. Both approved files changed and the regression and feature gates passed. The accepted proposal remains separate from the starter repository.

`repair_assessment.py` runs a separate raw Python protocol with up to three attempts per problem. It sends the task and starter source on the first attempt. Failed attempts receive the previous candidate and bounded verifier diagnostics. The model never receives reference answers. Each response is saved for inspection, and the report records first-attempt and final results, tokens, calls and timing. Test diagnostics can reveal examples and assertions. The repaired score measures feedback-assisted performance on these same cases. Keep this suite out of training and use fresh, independently authored tasks for future generalization claims. The original one-shot report remains unchanged.

```powershell
git pull --ff-only
python repair_assessment.py --budget-min 5 --attempts 2 --allow-execute-generated-code
```

The run uses one warm local model and writes its report under LocalAI/coding-assessments/repair-*. Generated Python runs with the operator's OS privileges. A time budget can leave tasks unattempted. No model weights are changed.

For single-file patch-first jobs, a failed JSON patch or failed verification now uses raw Python for the second attempt. The existing scoped edit and verifier gates remain in place.

Validation: 164 tests ran in the available Linux copy, with 163 passes and one Windows-only skip. Six new tests cover feedback repair, malformed source, timeout handling, one server load, explicit authorization and single-file fallback. The new live assessment has not been run on the Windows model.

## V10.8: comparison values in repair feedback

The Windows V10.7 raw Python run passed 5 of 12 on the first attempt and 6 of 12 after one retry. It used 19 model calls, 3,379 tokens and 122.094 seconds. The earlier JSON run used a different protocol, so its 4 of 12 score does not isolate the effect of feedback.

The default repair assessment now adds comparison values and relevant test variables when a failed check can be diagnosed. A bounded second subprocess reruns the candidate with instrumented assertions. The original unmodified checks determine the score. Reruns execute generated code again with the operator's privileges. Timeouts or unavailable diagnostics fall back to the original failure output. The report records the feedback sent. Use `--feedback plain` for the previous feedback protocol.

```powershell
git pull --ff-only
python repair_assessment.py --budget-min 5 --attempts 2 --allow-execute-generated-code
```

To retest only the six tasks that remained unsolved in the reported run, use

```powershell
python repair_assessment.py --tasks interval rounding topology rolling_totals matrix_product fraction_reduce --budget-min 3 --attempts 2 --allow-execute-generated-code
```

Subset scores use only the selected tasks. Compare matching task sets. The suite has already been exposed to repair feedback, so use fresh independent tasks for generalization testing. Model weights are unchanged. Live accuracy with the new feedback remains unmeasured.

## V10.9: inspect saved failures and collect multiple counterexamples

The Windows V10.8 subset passed 3 of 6 after repair, with 2 first-attempt passes. The unresolved tasks were rounding, topology and matrix_product. The summary alone does not establish why the candidates failed.

The default `--feedback cases` diagnostic pass can collect up to four failed assertions, including comparison values and relevant variables. Original checks remain authoritative. The diagnostic pass executes generated code again, under the operator's OS privileges, with a short timeout. Use `--feedback values` for the previous first-failure protocol.

Inspect existing saved responses without loading a model or executing code

```powershell
git pull --ff-only
$report = "E:\LocalAI\coding-assessments\repair-92680b46afe94dc38bde3d582aa410aa\result.json"
python inspect_repair.py "$report" --tasks rounding topology matrix_product
```

To recheck those saved candidates with the current diagnostic collector, explicitly authorize execution. This uses no model calls.

```powershell
python inspect_repair.py "$report" --tasks rounding topology matrix_product --diagnose --allow-execute-generated-code
```

Validation covers multiple failures, bounded collection, exceptions and saved-report inspection in the available Linux environment. Live 4B accuracy with the new feedback remains unmeasured.

## V10.10: targeted retry evidence

The inspected Windows responses showed three repeated errors. The rounding
candidate lost fixed decimal formatting and precision. The topology candidate
accepted a cycle without raising. The matrix candidate paired rows from both
matrices. These examples explain the failures in that run.

The cases diagnostic now identifies the failing operand in an AND assertion
and records recent direct candidate calls and their return values. This also
helps when a test expected an exception. Bounded feedback keeps complete JSON
when possible. Retry prompts in the assessment, filewise and patch-first routes
include guidance selected from the verifier evidence. The first attempt and
authoritative checks remain unchanged.

To test only the three unresolved cases after pulling

```powershell
git pull --ff-only
python repair_assessment.py --tasks rounding topology matrix_product --budget-min 2 --attempts 2 --allow-execute-generated-code
```

The diagnostic pass executes generated code again with the operator's OS
privileges. The prior cases have already received feedback. Use fresh tasks to
measure generalization. This update changes prompts and diagnostics and leaves
model weights unchanged. Live Windows model accuracy remains unmeasured.

## V10.11: fresh-solution retries and repair tuning data

The Windows V10.10 run passed 0 of 3 selected tasks. The matrix retry had the
same answer hash as its first attempt. The topology candidate raised an error
for a valid mapping. The rounding retry produced a type error. The report
contains hashes and diagnostics. Full responses are in its sibling
`responses` directory.

Cases feedback now includes the failing candidate frame and arguments when an
exception occurs. Failed attempts can restart from the original source with
the counterexample. Rebuild retries use temperature 0.2 and a recorded seed.
Invalid source still gets a source-repair retry. The report records each
attempt's strategy and marks identical repeated candidates.

The default cases protocol is `raw-python-feedback-rebuild-v5`. Use
`--retry-mode repair` to retain the previous candidate in the retry prompt.
These modes use the same independent checks. Live accuracy remains unmeasured.

```powershell
git pull --ff-only
python repair_assessment.py --tasks rounding topology matrix_product --budget-min 2 --attempts 2 --allow-execute-generated-code
```

The checked-in `training/repair_v1` corpus contains 24 training records from
12 authored task families and 8 validation records from 4 separate families.
Each family has repair and rebuild variants. It excludes the coding assessment
task families. The manifest records group IDs and file hashes. These are
small seed datasets for tuning experiments. No model weights have been trained.

Regenerate a separate copy with the fixed authored examples

```powershell
python repair_curriculum.py --export "E:\LocalAI\repair-training-export-v1"
```

Export validates the authored candidates and targets and creates a new
directory. Training requires a compatible training environment and base
checkpoint. Keep validation groups out of training.

## V10.12: offline, verifier-guided source search

The V10.11 Windows rebuild run passed 0 of 3. Its report shows the retry
failures, but the generated source lives in the adjacent `responses` folder.
Stop repeating the GPU run for these cases. Search the saved candidates locally
with the original assessment checks

```powershell
git pull --ff-only
$report = "E:\LocalAI\coding-assessments\repair-3b7530010d6446b1a2fd6fea2e2c4e1e\result.json"
python repair_search.py "$report" --budget-sec 45 --allow-execute-generated-code
```

The search verifies response hashes and tries bounded syntax transformations.
These include fixed-point integer formatting, recursion-stack checks, iteration
over columns and index changes. The original checks decide which candidates are
saved. The search creates a separate `local-search-*` directory beside the
report, with `search.json` and any verified Python candidates. It leaves the
original report and project source untouched. It uses zero model calls.

Generated code executes with your OS privileges. The time budget and candidate
limit bound the search. Use `--tasks` to select cases and `--limit` to change
the per-task candidate limit. A passing candidate meets the existing checks.
Review it for behavior outside those checks. This is an offline assessment tool;
the production coding routes do not yet run this search automatically.

Local tests cover the transformations and independent verification using
authored examples. The saved Windows responses have not been searched here.

## V10.13: index bounds in local repair search

The Windows offline search recovered rounding and topology with zero model
calls. Matrix multiplication exhausted its 32 candidate checks.

The search now derives index bounds from the containers indexed in each loop.
It also tries changing related bounds together. This handles rectangular
containers whose row and column counts differ. Candidates still need to pass
the original checks.

Retry only the remaining case using the same saved report

```powershell
git pull --ff-only
python repair_search.py "E:\LocalAI\coding-assessments\repair-3b7530010d6446b1a2fd6fea2e2c4e1e\result.json" --tasks matrix_product --budget-sec 30 --allow-execute-generated-code
```

The earlier verified candidates remain in the earlier search directory.
The new run writes a separate directory. The Windows matrix source has not
been tested with the new search yet.

## Try an alternate local model

The standard JARVIS model remains the default. To try a GGUF stored under
`E:\LocalAI`, close any running JARVIS session and start it with `-Model`.
Alternate models run without MTP or prompt lookup by default. Use `-GpuLayers`
to limit GPU memory usage and `-ContextSize` to set the context length.

```powershell
Set-Location E:\LocalAI\Local-LLM-Agentic-Harness
.\start_jarvis.ps1 -Model "E:\LocalAI\models\experiments\IFM--K2-Horizon-3.7B-GGUF\K2-Horizon-4B-Q4_K_M.gguf" -GpuLayers 16 -ContextSize 4096
```

The K2 model is experimental. Its CPU smoke checks passed two of three cases,
and GPU speed and full JARVIS task quality still need measurement. If memory
allocation fails, lower `-GpuLayers`. Run `start_jarvis.ps1` without these options
to return to the standard model.

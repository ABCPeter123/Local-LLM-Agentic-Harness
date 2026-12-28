# JARVIS project map

Start here for orientation, then read the linked source and recent logs for the task. This map is an index, not a substitute for current code. Updated 2026-12-25; paths are relative to this checkout.

## Goals and constraints

- Active checkout: `E:\workspace\jarvis-freefall`, branch observed: `jarvis-freefall-integration`. Check Git before editing. Do not move the workspace or modify `E:\freefall`.
- JARVIS and Freefall are modes of one assistant and should share a single local Qwen runtime. Avoid competing model processes. Freefall is continuous conversation and desktop control; JARVIS uses the wake phrase in normal voice mode.
- User wants fast Parakeet transcription, a transparent floating response window, microphone and speech controls, task progress, truthful action verification, and general desktop capabilities.
- Inspect recent relevant state/logs in `E:\workspace\jarvis-freefall\jarvis-data\state` before changing code. Never expose credentials or put runtime data in Git. See `AGENTS.md` for workflow and CI.

## Task routing graph

| Task | Entry points | Follow edges to |
| --- | --- | --- |
| Startup and model | `start_jarvis.ps1`, `jarvis.py`, `engine.py` | `jarvis_runtime.py`, `jarvis_runtime_profile.py`, `jarvis_inference.py`; runtime selection and server context |
| Voice, wake word, transcription | `jarvis_live_audio.py`, `jarvis_parakeet.py` | `jarvis_audio_core.py`, `jarvis_audio_host.py`, `jarvis_speech_gate.py`, `jarvis_mobile_transcribe.py`; vendored Freefall STT: `vendor/freefall/src/freefall/audio/stt.py` and `vendor/freefall/src/freefall/audio/local_speech.py`; `FREEFALL_INTEGRATION.md` |
| Freefall conversation and mode | `jarvis_freefall.py`, `jarvis_freefall_conversation.py` | `jarvis_freefall_chat.py`, `jarvis_freefall_intent.py`, `jarvis_freefall_model_proxy.py`, `jarvis_freefall_tasks.py` |
| Desktop actions and verification | `jarvis_freefall_worker.py`, `jarvis_freefall_tools.py` | `jarvis_desktop.py`, `jarvis_desktop_tools.py`, `jarvis_desktop_semantic.py`, `jarvis_freefall_plan.py`, `verification_loop.py` |
| Floating response and UI | `jarvis_response_overlay.py`, `jarvis_overlay_window.py` | `jarvis_react.js`, `jarvis_react.css`, `jarvis-web/`; check actual active UI before editing |
| CI and checks | `jarvis_ci.py`, `AGENTS.md` | tests matching the `test_jarvis*.py` pattern, plus `test_orchestrator.py`, `test_project_graph.py`, and `test_agent_delegate.py` |
| Multi-agent delegation | `delegate.ps1`, `agent_delegate.py` | 100% hands-free headless runner (`doctor`, `run`, `chain`) for `qwen` (local `127.0.0.1:8081`), `codex`, and `gemini` (`agy`), with Qwen slot lock, low-effort cost guard, and audit logs in `E:\workspace\jarvis-freefall\jarvis-data\state\delegations` |
| Existing source dependency graph | `project_graph.py` | static Python and relative JS import edges; approximate, dynamic imports may be absent. `README.md` V7.4 describes its cache. |
| Product behavior | `JARVIS.md`, `FREEFALL_INTEGRATION.md` | historical documentation; check current implementation and logs before relying on version-specific claims |

## Evidence and current setup

- Sandbox launcher `E:\workspace\orca-qwen-sandbox\start_shared_qwen.py` requests 32768 context. On 2026-12-25 its server log showed Qwen3.5-4B Q4_0 and one 32768-token slot; the fresh Orca Qwen client displayed 32.8k and returned `QWEN_READY`. These observations are session-specific, not a guarantee after restart.
- Orca orchestration (verified 2026-12-25, Orca v1.4.319): installed agent IDs are `qwen-code` (default local), `codex`, `antigravity`, and `claude` (signed out). Never pass `--agent qwen` (`agent_unconfigured`). Orca reports `provider_unsupported` for `qwen-code` prompt delivery on startup; verify via `worker-read` / `terminal read` and resend the `brief` if the worker prompt stayed empty. `Bash(orca *)` and `Bash(ORCA *)` are allowed in `~/.qwen/settings.json`.
- Orca workspace instructions: Qwen first; Codex for difficult integration or review; Gemini for independent review when warranted. Use low-cost paid models and low effort; high-spending models and effort are disallowed unless the user changes that preference. Check rolling usage and send bounded evidence.

## Maintenance

For each task, start with the relevant row, inspect current code and logs, and record the exact observed result in the task handoff. Update this map when an entry point, ownership, invariant, or verified runtime setup changes. Add concise nodes and explicit edges with source paths; mark observations with dates and distinguish goals from verified behavior. Do not paste secrets, large logs, or chat history here.

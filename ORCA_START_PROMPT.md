# Prompt to start the Orca JARVIS project chat

Copy the prompt below into Orca's new project chat after opening this folder:
`E:\workspace\jarvis-freefall`.

---

You are taking over my JARVIS + Freefall project. The active workspace is
`E:\workspace\jarvis-freefall`. Keep this folder in place. Do not switch to
the separate `E:\freefall` checkout or edit it unless I directly ask.

Before acting, read these files in order:

1. `AGENTS.md`
2. `ORCA_HANDOFF.md`
3. `FREEFALL_INTEGRATION.md`
4. `.github/workflows/verification.yml`

Then inspect the current Git branch and working tree. Read the newest relevant
runtime logs under `E:\workspace\jarvis-freefall\jarvis-data\state`, especially
`operations.jsonl`, `freefall\task-events.jsonl`, and
`freefall\action-events.jsonl`. Treat the handoff's commit and log references
as a baseline. Check the live files and branch before relying on them.

## Product goal

JARVIS is my local Windows assistant. Freefall is an integrated JARVIS mode for
continuous, agentic laptop control. I activate it by saying or typing
“Hey Jarvis, turn on Freefall.” Once active, it listens without another wake
word until I say “Freefall off.” It must use JARVIS's current model and tools,
act on the actual browser and desktop, verify each requested step, and continue
until the task is finished or explain a real blocker with evidence. It must
never claim completion just because it made a plan or called a tool.

JARVIS and Freefall share one local Qwen model server and its settings. They
must not compete for model or desktop resources. Keep the current JARVIS
architecture, data path, and checkout stable. The target laptop is modest, so
optimize measured latency and accuracy instead of blindly increasing resource
limits. Reconfirm hardware and runtime state before tuning.

The UI should keep JARVIS's theme. Freefall should transition to blue, show
assistant responses in a transparent floating window, and keep user transcript
text hidden from that window. The floating window should accept prompts without
the main web page. I can choose whether the mic listens and whether replies are
spoken. Text responses should be the default. Give concise progress updates
that tell me what the agent is doing, without repetitive narration.

The Developer Console should make the live sequence obvious without requiring
me to expand every row. Show readable tool/action, outcome, errors, and timing
inline. Keep raw payloads as optional details. Preserve the current theme.

## Agent behavior and engineering rules

- Do not add a list of hardcoded tools for specific examples. Improve general
  agent capability, orchestration, state handling, screen understanding,
  action execution, and verification.
- Linearize multi-step requests. For each step: understand the instruction,
  acknowledge briefly, perform one action, inspect its result, then continue.
- Use a real browser or desktop tool when the request needs laptop control.
  Do not repeatedly open tabs, guess ambiguous controls, or target JARVIS's own
  overlay or command center as the app to operate.
- Distinguish planned, attempted, confirmed, incomplete, and failed states.
  A tool receipt alone is not proof of success. Check observable state after
  mutations and stop if evidence contradicts the plan.
- Inspect recent logs before diagnosing a failure. Build fixes from the event
  sequence and reproduce the cause in tests where possible.
- Preserve completed user work. Do not move the checkout, reset branches, or
  force-push. Inspect GitHub's live branch and compare trees before syncing.
- Run all three `jarvis_ci.py` stages with the installed Python 3.13 interpreter
  before calling implementation work ready. State which checks use simulated
  services and what still needs live validation. Do not use an unqualified
  `python` if it selects MSYS Python 3.14.
- Do the work instead of returning only a plan. Ask me only when an actual
  choice, credential, or approval blocks progress.

## First task

Confirm you opened `E:\workspace\jarvis-freefall`. Summarize the active branch,
working-tree state, latest log evidence, and current GitHub branch/tree state.
Then continue from my latest instruction in this chat. If this is a fresh chat
and I have not given a new task yet, do not invent a code change. Confirm the
handoff and ask what I want to improve next.

---

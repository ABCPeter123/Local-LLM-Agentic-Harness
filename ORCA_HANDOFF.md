# JARVIS + Freefall project handoff

Updated: 2026-12-25

## Start here

- Workspace folder: `E:\workspace\jarvis-freefall`
- Current branch: `jarvis-freefall-integration`
- Project rules: [AGENTS.md](AGENTS.md)
- User-facing mode and launch notes: [FREEFALL_INTEGRATION.md](FREEFALL_INTEGRATION.md)
- Main JARVIS notes: [JARVIS.md](JARVIS.md)
- CI workflow: `.github/workflows/verification.yml`
- Local state and logs: `E:\workspace\jarvis-freefall\jarvis-data\state`
- Separate upstream Freefall checkout: `E:\freefall`, leave it untouched

Use this repository as the source of truth. Do not move the workspace. Do not
replace it with `E:\freefall` or the older `E:\LocalAI\Local-LLM-Agentic-Harness`
path in stale documentation.

## What we are building

JARVIS is a local Windows desktop assistant with voice, a browser command
center, a transparent floating response window, and tools for files, browser
research, and desktop interaction. Freefall is a conversational, agentic mode
inside JARVIS. The user activates it through JARVIS, then talks continuously
without repeating the wake word until Freefall is turned off.

Freefall must extend the current JARVIS architecture. It shares JARVIS's local
Qwen model server and runtime settings. JARVIS should stop competing for model
resources while Freefall owns the conversation. Freefall should use the same
general agent capabilities JARVIS already has, coordinate multi-step tasks in
order, take actions, inspect the results, and continue until the request is
verified or clearly blocked. It must not claim completion from a plan or an
action call alone.

The desired interaction is:

- Keep JARVIS's visual theme. Freefall activation has a blue mode transition.
- Show only assistant responses in the transparent floating window. Do not
  expose the user's live transcript there.
- Provide floating text input so a prompt can be sent without the main page.
- Let the user mute the microphone and toggle spoken replies. Keep text replies
  as the default experience unless the user enables voice.
- Give brief, useful progress updates during longer tasks. Keep them factual
  and avoid repetitive narration.
- Make developer logs readable at a glance. Show action, result, error, and
  timing directly. Technical payloads can be optional details.
- Keep normal JARVIS and Freefall fast on the user's laptop. Avoid duplicate
  model servers, duplicate screenshots, unnecessary context work, and idle
  resource contention.

## Current implementation map

| Area | Main files |
| --- | --- |
| Main agent and orchestration | `jarvis.py`, `agent.py`, `jarvis_runtime.py`, `jarvis_tool_runtime.py`, `jarvis_tool_routing.py`, `jarvis_freefall.py` |
| Freefall planning and task lifecycle | `jarvis_freefall_plan.py`, `jarvis_freefall_tasks.py`, `jarvis_freefall_conversation.py`, `jarvis_freefall_chat.py`, `jarvis_freefall_worker.py` |
| Desktop/browser interaction | `jarvis_desktop.py`, `jarvis_desktop_tools.py`, `jarvis_desktop_cycle.py`, `jarvis_desktop_semantic.py`, `jarvis_freefall_browser.py`, `jarvis_browser_workspace.py` |
| Shared inference/model lifecycle | `jarvis_inference.py`, `jarvis_freefall_model_proxy.py`, `jarvis_instance.py`, `jarvis_runtime_profile.py`, `start_jarvis.ps1` |
| Voice input/output | `jarvis_live_audio.py`, `jarvis_audio_host.py`, `jarvis_parakeet.py`, `jarvis_speech_output.py`, `install_jarvis_parakeet.py` |
| Floating overlay and browser UI | `jarvis_overlay_window.py`, `jarvis_response_overlay.py`, `jarvis-web/developer_panel.jsx`, `jarvis-web/orb_workspace.css`, generated `jarvis_react.js` and `jarvis_react.css` |
| Logs and state | `jarvis_json_records.py`, `jarvis_milestones.py`, `jarvis_speed_log.py`, `jarvis_freefall_metrics.py`; runtime data lives outside the repo under `E:\workspace\jarvis-freefall\jarvis-data\state` |
| Verification | `jarvis_ci.py`, `test_jarvis_toolkit.py`, `test_jarvis_freefall*.py`, `jarvis-web/freefall_theme.test.cjs`, `.github/workflows/verification.yml` |

Read the focused source and tests before editing. The repository is large, so
avoid dumping all files or scanning unrelated historical V7 agent material.

## Current behavior and recent repair

Freefall shares the standard Qwen vision server. It uses Parakeet for
transcription, supports continuous conversation, and uses desktop/browser
tools through the integrated JARVIS agent. The user has repeatedly asked that
the system act on the laptop, not answer with a confident description of work
that it did not perform.

The latest investigated task logs showed Freefall selecting the JARVIS floating
reply overlay or the JARVIS command-center browser window as its own target.
It then tried to inspect or operate the wrong surface, including seeing its
own developer logs. This produced repeated ambiguous-control and unknown
operation errors. The user cancelled the task. The latest repair excludes
JARVIS windows from implicit target choice, blocks desktop actions against the
JARVIS UI, and opens a new browser tab when navigation would otherwise replace
the command center. It also avoids repeatedly raising the floating overlay and
keeps the overlay prompt input stable during redraws.

The Developer Console was updated to show readable action results and errors
directly in each log card. Raw technical details remain expandable. This is
the latest implementation, not a guarantee that live desktop behavior is
perfect. Confirm it with new logs and a real task after starting JARVIS.

## Verification and run commands

The staged CI is the project's standard quality gate. The GitHub Actions
workflow runs all three stages on Windows with Python 3.13 and Node 22:

```powershell
Set-Location E:\workspace\jarvis-freefall
$python = Join-Path $env:USERPROFILE 'AppData\Local\Programs\Python\Python313\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Python 3.13 was not found.' }
& $python -B jarvis_ci.py static
& $python -B jarvis_ci.py prompts
& $python -B jarvis_ci.py full
```

`static` checks syntax and tool registration. `prompts` also exercises system
coordination and simulated user prompts. `full` includes the complete Python
regression suite and browser tests. Prompt tests use simulated services. They
do not prove live microphone recognition, real-model output, desktop action
success, or current network behavior. Do not claim those were tested unless
you test them directly. Use Python 3.13. The shell's unqualified `python` may
select the MSYS Python 3.14, which makes runtime-discovery coordination tests
fail before app behavior is exercised.

Validation completed for this handoff on 2026-12-25 with Python 3.13.9:

- `static`: passed; parsed project Python and checked 43 tool definitions.
- `prompts`: passed; 98 coordination tests and 47 simulated-prompt tests.
- `full`: passed after the Windows path fix; 497 Python regression tests (15
  skipped) and 7 browser checks. Total run time was about 60 seconds.
- Live model, microphone, real desktop actions, and live web access were not
  exercised by these CI checks.

GitHub Actions exposed a Windows 8.3 path alias issue that the local run did
not hit initially. Browser asset containment and the focused test loader now
canonicalize long and short path spellings. Symlink and reparse-point checks
still inspect the original path. A Windows-only short-path regression test
covers this. The full local suite passed after that fix. GitHub Actions also
showed that its browser test dependency was missing on clean runners, so the
workflow now installs the locked `jarvis-web` dependencies with
`npm ci --prefix jarvis-web`. Check the run for the latest commit before
reporting pushed changes as fully green.

Start the integrated app from this checkout:

```powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1
```

The launcher defaults to shared data in `E:\workspace\jarvis-freefall\jarvis-data`, uses the
existing model/runtime under `E:\LocalAI`, and starts the dashboard and
Freefall-capable voice path unless flags change that behavior. `-NoDashboard`
suppresses opening a browser. Inspect `start_jarvis.ps1` before changing launch
settings.

Useful current logs include:

- `E:\workspace\jarvis-freefall\jarvis-data\state\operations.jsonl`
- `E:\workspace\jarvis-freefall\jarvis-data\state\freefall\task-events.jsonl`
- `E:\workspace\jarvis-freefall\jarvis-data\state\freefall\action-events.jsonl`

Use the latest timestamped run. Establish what failed from the event sequence,
tool arguments, results, and cancellation state. Do not infer success from the
assistant's final wording alone.

## Git and GitHub state

Remote: `https://github.com/ABCPeter123/Local-LLM-Agentic-Harness.git`

At handoff time, local HEAD is `55434a7b8bf8d9487712d81eae49711277559618`
(`Keep Freefall focused on target apps and clarify logs`). The latest verified
GitHub branch head was `564a740c914a264548a34f2617ac8b7154b3eafc`, and its tree
matched local HEAD exactly (`210f6fff3db3d0cdd078b4ec53080da35dadef64`). The
commit IDs and histories differ because prior GitHub connector commits wrote
the same trees with different metadata/parents. The local remote-tracking ref
is stale at `8eeb14a` and Git reports two commits ahead. That report does not
mean the current files are missing from GitHub.

The current agent shell could not resolve or connect to GitHub, even when
testing a fixed GitHub IP. GitHub connector access worked. Do not force-push,
reset, or rebase to hide this discrepancy. First inspect the actual branch
head and compare trees. If shell Git access becomes available, reconcile the
local and remote commit histories with a safe fetch/rebase or a new branch.
Do not overwrite remote work.

The commit and tree hashes above describe the code baseline before these
handoff documentation edits. Check the live branch after this handoff commit.

## User preferences and engineering constraints

- The user values complete, working changes and expects the CI stages to run
  before a change is called ready. Do the work, do not stop at a plan.
- The user wants autonomous laptop control, not a collection of narrow,
  task-specific hardcoded tools. Improve general perception, planning,
  orchestration, execution, and evidence loops.
- For multi-step work, handle one action at a time: understand, acknowledge
  briefly, act, inspect evidence, and continue until all steps finish.
- Keep JARVIS and Freefall on one local model slot. Avoid competing inference
  servers and expensive redundant screenshots or context preparation.
- Preserve the existing JARVIS architecture and workspace. Do not edit the
  separate upstream `E:\freefall` checkout.
- Do not overstate tests. Label simulated versus live verification clearly.
- Avoid unnecessary user prompts. Ask only when a real decision or credential
  is required.

## First actions for the next agent

1. Read `AGENTS.md`, this file, and `FREEFALL_INTEGRATION.md`.
2. Inspect `git status`, branch, and the latest relevant logs before changing
   code. Confirm the active workspace is still this folder.
3. Compare the current GitHub branch head and tree with local HEAD. The values
   above are the handoff baseline, not proof of the state at a later time.
4. Ask the user for the next concrete goal only if their prompt does not say
   what to do. Otherwise begin implementation.
5. Run staged CI and report exact passed/skipped counts and any live behavior
   that remains unverified.

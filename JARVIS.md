# Jarvis local assistant

Jarvis runs the installed LocalAI model and opens a local command interface.
The optional voice pack adds local English speech recognition, wake detection and
Kokoro speech with selectable female voices.

## V18 reliability and research

The command center shows the current phase, actual tool and model call counts,
and the latest measured decode rate during pauses. The chat shows recent major
changes and checks. The operational log retains detailed tool activity.

Live and final speech use the same Whisper settings. A preview stops when the
utterance ends, and the final pass can use a second recognition worker. The
microphone reopens up to three times after a stream failure. Check the input
device and dropped frames with

~~~powershell
python jarvis.py --check-microphone
~~~

Public search uses Brave and Tavily when their API keys are configured in the
environment. Set `BRAVE_SEARCH_API_KEY` or `TAVILY_API_KEY` before launching.
The `JARVIS_` prefix is also supported. Keep keys outside the repository. API
usage and charges depend on your provider account. Without keys, Jarvis uses
public search and news feeds. Recent news requires a publication date within
seven days. If no dated results are available, Jarvis reports that it could not
verify recent news.

For independent investigations, `delegate_research` runs up to three read-only
agents. They share the loaded model and serialize inference on its single slot.
Their file and web work can overlap. The main agent handles edits and checks.
Use `--allow-commands` to enable local commands and tests. Desktop control is
available with `--allow-desktop`.

Run the focused regression tests with

~~~powershell
python -m unittest test_jarvis_v18 test_jarvis_v17 test_jarvis_audio test_jarvis_ui
~~~

## V13 command center

Install the enhanced voice pack once after updating the repository. The installer
downloads the local Kokoro and Vosk models, verifies their checksums, and caches
spoken acknowledgements for three voices. Existing Whisper assets are reused.

~~~powershell
git pull --ff-only
python jarvis.py --workspace . --allow-commands --allow-web --install-voice
~~~

Start subsequent sessions without the installation flag.

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web
~~~

Voice requests receive a cached spoken acknowledgement while the task runs.
Replies are synthesized in short chunks and play locally. Typed requests remain
silent. Choose Heart, Nicole or Sarah and preview the voice in Command. The
microphone uses a streaming Vosk wake detector and Whisper confirms the phrase
before executing a command. A short tone indicates a candidate wake phrase.
The original voice remains available until you install the enhanced pack.

Change directory opens a local folder picker. Switch workspaces when no task is
running. Files displays an interactive size map and source viewer. Git history
shows parent links, branches and recent commits. The command view shows tool
actions, current phase and measured token speed.

Tasks now continue across inference windows. The supervisor saves checkpoints,
reconnects after inference failures and retries with increasing delays when
progress stalls. Stop and save pauses the task. Resume it in Command, or use
the same workspace and permissions from PowerShell.

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web --resume
~~~

A running task resumes after a service restart when its permissions match.
An interrupted tool operation is not replayed automatically. The agent checks
current evidence before taking another action. A task that cannot make progress
can remain open until stopped. Use Discard in Command to release a saved task.
The checkpoint stays on disk for inspection.



The local React command center includes a live task trace, live project previews,
a microphone signal meter, and a Monitor tab. Monitor shows CPU, memory, disk,
NVIDIA GPU utilization, temperature, VRAM, power and clocks where available.
Files opens a bounded workspace index and text viewer. Git history opens recent
commits and changed-file summaries. Telemetry stays on the local machine.

Decode speed, prefill speed and request throughput are separate readings.
A tilde marks estimated streaming speed. Server-reported timing replaces the
estimate when available. The profile panel lists the actual requested model,
GPU layer count, MTP depth and launch settings. These settings describe the requested launch.
Actual offload and optimal speed depend on the runtime and hardware. GPU
telemetry requires the NVIDIA driver and nvidia-smi.

With --allow-commands, Jarvis can run normal argv commands or PowerShell
scripts with your Windows account privileges. PowerShell can use an absolute
working directory such as E:\LocalAI. The runtime inventory finds existing
Python installations and pip. Bare python and pip commands select a
pip-capable project environment or compatible CPython. PowerShell receives
that interpreter's directory on PATH when one is available. Local Python
edits check syntax and newly introduced imports against known local exports.
Use inspect_api to see a module's public signatures without importing it.

Start with the existing installation

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web
~~~

Open Monitor in the browser. The prebuilt interface needs no Node installation.
To rebuild the interface after editing its source

~~~powershell
Set-Location .\jarvis-web
npm ci
npm run build
Set-Location ..
~~~

The microphone worker now selects a supported device sample rate and converts
it to 16 kHz. Wake detection can show an early listening state while the
complete phrase is confirmed. Typed requests stay silent. Voice replies remain
optional. Check the installed local microphone without loading the model

~~~powershell
python jarvis.py --list-microphones
python jarvis.py --check-microphone
~~~

Set JARVIS_MIC_DEVICE to a device index before starting if the wrong input is
selected. Install the voice pack once with --install-voice if needed.

## Install and start

Stop the previous Jarvis session with Ctrl+C. From the harness checkout in PowerShell

~~~powershell
git pull --ff-only
python jarvis.py --workspace . --allow-commands --allow-web --install-voice
~~~

The installer creates an isolated environment under E:\LocalAI\jarvis-voice.
It downloads faster-whisper base.en, Piper Cori high and their dependencies.
It uses CPU speech inference. If a compatible 64-bit Python 3.11 or 3.12 is
missing, it attempts a user-scoped Python 3.11 installation through winget.
The download needs internet access. Once installed, speech runs locally.

On later launches omit --install-voice

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web
~~~

Replace the dot with your project directory. Set --root if LocalAI is installed
outside E:\LocalAI. The browser opens at http://127.0.0.1:8765/ . The terminal
prints the URL if it does not open. Press Ctrl+C to stop.

## Voice and controls

Say "Hey Jarvis", then speak when the voice panel shows Hearing command. The
local neural listener plays a short tone when it confirms a standalone wake
phrase. It keeps the microphone open during recognition to retain the start
of your command. You can also say
"Hey Jarvis, inspect the project" in one sentence. The neural recognizer requires
the wake phrase at the beginning of the captured utterance. It retries a
missing command once. Ordinary mentions of Jarvis do not qualify.

Click Talk once for local push-to-talk when the neural pack is installed. This
turns off wake listening. Click Enable wake word to resume it. The interface
shows the microphone signal, recognized requests, current model stage,
elapsed time, tool calls and expandable tool results. Speak replies controls
optional voice-request replies and starts off. Typed requests stay silent.
Starting a new request cancels pending browser playback. When the pack is missing, Windows System.Speech handles wake listening. Voice reply fallback uses an installed local browser speech voice when available.

The task view shows the actual file or query for each operation, expandable
results, elapsed time and output tokens. Decode speed uses the server's
generation timing when available. A tilde marks a live estimate from streamed
chunks. Prefill speed is reported separately. Request speed includes prompt
processing and other request latency.
Standalone website requests can produce a live draft and a sandboxed preview.
New standalone sites are saved under `jarvis-sites/site-<id>/index.html`.
Existing application requests use the normal workspace tools. Preview support
is for local HTML and its local assets.

Check the selected voice

~~~powershell
python jarvis.py --check-voice
~~~

List microphones and select one if the signal stays at zero

~~~powershell
& "E:\LocalAI\jarvis-voice\venv\Scripts\python.exe" .\jarvis_audio_host.py --assets "E:\LocalAI\jarvis-voice" --list-devices
$env:JARVIS_MIC_DEVICE = "1"
python jarvis.py --workspace . --allow-commands --allow-web
~~~

Choose an input device index from the list. Check Windows desktop microphone
permissions if the device cannot open. Without the neural pack Jarvis falls
back to Windows System.Speech. Use --no-voice to start without wake listening,
--console for the console voice interface, or --text for typed console input.

The PowerShell launcher opens the same interface

~~~powershell
.\start_jarvis.ps1 -Workspace .
~~~

Use --ui-port 8766 if the default port is occupied. Use --no-open to skip
automatic browser opening. The older project approval interface remains
available with python jarvis_projects.py.

The interface binds to loopback. Enabled commands run with your account
privileges and can access paths outside the workspace. Configured MCP tools
can also perform external actions.

## Voice credits

Cori high is the Piper UK English female voice trained on LibriVox recordings.
The voice model card lists the recordings as public domain. The installer pins
the model revision and retains its model card.

https://huggingface.co/rhasspy/piper-voices/blob/3001aba6a7e29fca16fd6174d4fac367951b7929/en/en_GB/cori/high/MODEL_CARD

The enhanced pack uses Kokoro, Vosk and faster-whisper. The confirmation model is
Systran/faster-whisper-base.en. Piper Cori remains the legacy fallback.

Kokoro: https://github.com/thewh1teagle/kokoro-onnx

Vosk: https://alphacephei.com/vosk/

## Tools and verification

Workspace tools list, search, read, edit and create files. Arithmetic, local
notes and system information are available too. --allow-commands enables
argv-based commands. --allow-web enables public web search and page reads.
These flags are off when starting jarvis.py directly without them.

Jarvis checks changed files after edits. It parses Python and HTML, checks
JavaScript syntax when Node.js is available, and runs up to three Python
test files that import changed modules. The scoped check has a 50-second
budget. It reports skipped checks when a file type has no checker. It never
automatically discovers the entire test suite. To choose a verifier, use --verify-python with a
trusted test script, or --verify-json with a command array. --no-auto-verify
disables detection. Test execution uses your account privileges. Checkpoints
and notes are stored outside the workspace under the LocalAI root or the
fallback user state directory. The transcript and tool output can contain
project data.

For one immediate request without voice

~~~powershell
python jarvis.py --workspace . --allow-commands --task "Inspect the project and fix the failing tests"
~~~

The default 10-minute budget and 20 steps define one renewable inference
window. The supervisor continues until completion or an explicit stop.
--rounds remains accepted for compatibility. A passing verifier only covers
the checks it ran.

## Optional MCP tools

Provide a trusted JSON configuration with --mcp-config. Each configured
server starts over stdio for each request. The assistant can list and call its
tools without further prompts.

~~~json
{
  "servers": {
    "example": {
      "command": "C:\\path\\to\\server.exe",
      "args": []
    }
  }
}
~~~

Use your actual server command and arguments. MCP calls may have external
effects. HTTP MCP transports are not supported by this client.

Windows microphone capture, playback and the GPU runtime require validation on your machine. Automated tests exercise segmentation, wake parsing, the voice protocol, tool activity and the tool loop with controlled inputs.

## V14 CPU, RAM and disk acceleration

Jarvis defaults to `--performance auto`. It selects bounded CPU thread counts
and a host prompt cache based on available RAM. The `throughput` profile uses
more CPU workers and permits a larger cache. `baseline` keeps the original
launch settings. GPU layer and MTP settings remain unchanged.

Choose a folder on your SSD outside the workspace. Replace the example path
with your actual SSD path. The first run can copy and verify the model there.
The original GGUF stays in place.

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web --performance throughput --ssd-cache-dir "E:\JarvisCache" --stage-model
~~~

The staged copy is reused on later starts. Omit `--stage-model` if the model
already lives on the SSD or you do not want another copy. Disk prompt caching
is enabled when the installed server advertises both required flags. Monitor
shows whether it is available, the cache location, CPU threads and RAM cache
size. The repository index also caches source and retrieval metadata on disk.
It reads changed files in parallel and can parse larger cold indexes with
multiple CPU workers. Cached source and prompts may contain private project
data. Keep the cache in a private location.

Measure actual decode and prefill speeds on your machine. Close Jarvis and any
other model server before running this command. It starts each profile in
sequence and prints median timings.

~~~powershell
python jarvis_benchmark.py --ssd-cache-dir "E:\JarvisCache" --runs 3
~~~

SSD staging can improve model loading. Prompt caching can reduce repeated
prefill work. More CPU threads or RAM do not guarantee faster GPU decoding.
Use the benchmark and Monitor to compare results on your hardware.

## Save changes

Jarvis writes edits directly into the selected workspace. In Command, choose
Save changes to create a local ZIP of the current contents of selected files
recorded by the latest task. The archive includes a manifest and stays in
the workspace's Jarvis state directory. The dialog displays its full path.
It does not commit or upload files.

For Git history, inspect and commit the files you want to keep:

~~~powershell
git status
git diff
git add -- "path\to\file.py"
git commit -m "Save Jarvis changes"
~~~

Replace the example path with each intended file. New files appear in
`git status`. A local commit stays on your computer until you push it.
To extract a snapshot for inspection, use PowerShell `Expand-Archive` with
the displayed ZIP path and a separate destination directory.

## V15 capabilities and response style

JARVIS now uses direct, concise responses without decorative emojis. Source
code in fenced blocks is preserved. Command execution retains or invalidates
read receipts correctly. For workspace changes, the agent uses exact edit
tools and receives guidance when Python command syntax is invalid.

Open the Capabilities tab to view enabled tools, built-in workflows and
configured MCP servers. Select List MCP tools to query those servers. This
starts each configured local server. No external skills load automatically.

The same inventory is available without starting the model.

~~~powershell
python jarvis.py --list-tools --allow-commands --allow-web
python jarvis.py --list-tools --allow-commands --allow-web --mcp-config "C:\path\to\mcp.json" --list-mcp-tools
~~~

Replace the example path with a trusted MCP configuration. Add
`--tools-json` for JSON output. Tool exposure can vary with the task and
permissions.

The benchmark now prints a short table. Use `--json` for the full results.

~~~powershell
python jarvis_benchmark.py --ssd-cache-dir "E:\JarvisCache" --runs 3 --json
~~~

Use the measured results to select a profile. SSD prompt caching requires
runtime support. Repository caching and optional model staging still work
when disk prompt caching is unavailable.

## V16 voice, live workspace and connections

The enhanced voice path keeps the microphone open through the wake phrase and
command. It displays provisional text while you speak, then checks the final
transcription before submitting it. A short follow-up window opens after a
spoken reply. Say the wake phrase to interrupt a reply. The optional hands-free
mode also listens for speech during playback. Use headphones in that mode to
avoid picking up Jarvis's own speaker. Recognition can still make mistakes.

Install or update the enhanced voice pack once on Windows:

```powershell
python install_jarvis_voice.py --root "E:\LocalAI"
```

The installer reuses existing model files when possible. Start the browser UI
from your repository:

```powershell
python jarvis.py --workspace "E:\LocalAI\Local-LLM-Agentic-Harness" --performance auto --ssd-cache-dir "E:\JarvisCache"
```

The UI opens on the local machine. Typed requests stay silent. Spoken requests
use the selected voice. The orb shows microphone activity and the transcript
appears while you speak. The workspace view shows source changes and the
execution stream groups repeated reads. Select hands-free interruption in the
UI or add `--hands-free-barge-in` when using headphones.

### Desktop and web

Web search and page reads are enabled by default. Use `--no-allow-web` to
disable them. Windows desktop control requires an explicit launch option:

```powershell
python install_jarvis_desktop.py
python jarvis.py --workspace "E:\LocalAI\Local-LLM-Agentic-Harness" --allow-desktop --allow-commands --performance auto --ssd-cache-dir "E:\JarvisCache"
```

Desktop actions use your Windows session and can click, type, scroll and press
keys. Move the pointer to a screen corner to trigger PyAutoGUI's fail-safe.
Desktop inspection captures the current window and exposes accessible controls.
`--allow-commands` allows commands with your Windows user permissions. Omit it
when you only want the built-in file and verification tools.

### Account connections

```powershell
python install_jarvis_connections.py
python jarvis_connectors.py login gmail --client-secrets "E:\Secrets\google-desktop-client.json"
python jarvis_connectors.py login google --client-secrets "E:\Secrets\google-desktop-client.json"
python jarvis_connectors.py login youtube --client-secrets "E:\Secrets\google-desktop-client.json"
python jarvis_connectors.py login outlook --client-id "YOUR_MICROSOFT_APP_CLIENT_ID"
python jarvis_connectors.py status
```

Create a Google OAuth desktop client and enable the Gmail, Drive, Calendar and
YouTube Data APIs for the providers you use. Register a Microsoft public client
with delegated Microsoft Graph Mail.Read permission and enable device code
flow for Outlook. Logins store tokens in the OS keyring. Add `--allow-send`
to the Gmail or Outlook login command to request send permission. Sending
requires approval in the browser. You can also supply a short-lived access token
through `JARVIS_GMAIL_TOKEN`, `JARVIS_OUTLOOK_TOKEN`, `JARVIS_GOOGLE_TOKEN`
or `JARVIS_YOUTUBE_TOKEN`. YouTube public search accepts
`JARVIS_YOUTUBE_API_KEY`. Keep credentials outside the workspace.

```powershell
python jarvis.py --list-tools --list-mcp-tools
python jarvis_connectors.py disconnect gmail
```

For other MCP servers, pass `--mcp-config` with a JSON file. The client supports
local stdio commands and streamable HTTP endpoints. Map secrets to environment
variable names so the configuration contains no token values.

```json
{
  "servers": {
    "example": {
      "url": "https://example.com/mcp",
      "bearer_env": "EXAMPLE_MCP_TOKEN"
    }
  }
}
```

Third-party tool calls request browser approval. Headless runs deny calls that
need approval. Use `--no-connections` to disable configured account tools.

### Performance

The `auto` profile selects bounded CPU, batch and RAM cache settings. Use
`--performance throughput` to try a larger profile. Measure both on your
machine with `python jarvis_benchmark.py --ssd-cache-dir "E:\JarvisCache" --runs 3`.
The runtime must advertise disk caching before Jarvis enables it. To copy the
model to the selected SSD once, add `--stage-model` on startup. GPU utilization
and decode speed depend on the model, runtime and memory bandwidth.

The repository index builds term postings and local import edges for focused
retrieval. The accelerated index stores source text and metadata on the
selected cache disk. It checks file metadata before reusing cached entries.
The basic index stores derived metadata and checks file hashes.

The desktop and account installers share an isolated CPython environment at
`E:\LocalAI\jarvis-tools\venv`. Set `JARVIS_TOOLS_ROOT` before installation
and startup to choose another parent directory for `venv`.

## V17 live text, cache and email

Wake detection still uses Vosk. Command previews and final text now use the
same Whisper model and decoding settings. Preview updates run in a background
worker and replace older pending audio. The final pass transcribes the whole
utterance before submission. Talk once uses the same path. Live text can change
as more speech arrives, and preview speed depends on the CPU.

Command shows the latest request, recent edits and checks. The full tool history
is appended to `operations.jsonl` in the workspace's Jarvis state directory.
The log can contain project data.

The auto profile budgets up to 75 percent of currently available RAM after a
1 GiB reserve, capped at 8192 MiB. The throughput profile caps it at 12288 MiB.
This is a maximum host prompt cache size. On runtimes with slot saving,
Jarvis saves the single inference slot to the selected cache disk after tasks
and restores it on startup. Each model and launch configuration has its own
slot file. Slot files can contain private prompt data. A runtime without either
disk cache flags or slot saving still reports disk caching as unavailable.

Jarvis and its benchmark default to manual thermal mode. Application temperature
cutoffs and cooldown waits are disabled. Use `--thermal-mode guarded` to opt
back into them. GPU driver protection remains active.

The `email_status` tool reports configured accounts. `send_email` is available
when Gmail or Outlook has send permission. A send requires browser approval.
The existing login commands can enable sending with `--allow-send`.

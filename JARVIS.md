# Jarvis local assistant

## Explicit JSON requests

JARVIS can use a supplied JSON Schema for a self-contained answer. For example

~~~text
Return only JSON. The box is named pens and contains 3 items.
JSON Schema: {"type":"object","properties":{"name":{"type":"string"},"count":{"type":"integer"}},"required":["name","count"],"additionalProperties":false}
~~~

It checks supported schema constraints locally and retries once if needed.
Schema checks establish the shape of an answer. They cannot establish the
meaning of arbitrary generated values. Explicit signed-cent ledgers and active
record filtering and sorting can run directly without a model call. Requests
that need files, tools, or an unsupported schema use the normal agent.

## Mobile access

From PowerShell, run

~~~powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1 -Mobile
~~~

Scan the floating Mobile QR pairing window with your phone camera on the same
trusted Wi-Fi. Open the link to pair. The phone opens on the orb. Tap the orb
or chat button to open the floating chat, and close it when finished. Other
windows stay closed. New code pairs another phone. Stop mobile access disconnects
all phones. If the wrong adapter is selected, use `-MobileAddress 192.168.1.20`
with the PC's private IPv4 address. Windows may ask for private-network firewall
access. You can also open the QR window from the desktop dock and enable access.

### Phone microphone (browser voice on paired phone)

Tap the microphone in the paired phone browser to start a voice conversation with JARVIS on your PC. This uses the phone's browser microphone over HTTPS and is separate from outbound cellular phone calling below. JARVIS sends each spoken
turn after a pause, answers aloud, and resumes listening. Tap the stop button
to end listening and playback. A task already submitted continues until it
finishes or you stop it in chat. The browser stops voice when the page goes into
the background. The PC needs the JARVIS voice pack for local transcription and
speech. Install it once if needed

~~~powershell
python jarvis.py --workspace . --install-voice
~~~

Stop JARVIS after installation, then launch with `-Mobile` as above.

Phone browsers require trusted HTTPS for live microphone access. In the desktop
QR window, select **Set up HTTPS and show QR**. OpenSSL or Git for Windows is
required. Scan the certificate QR on trusted Wi-Fi. The browser downloads an
iPhone configuration profile or Android CA certificate. The operating system
requires you to approve installation. The QR expires after ten minutes. Select
Show certificate QR to make another.

The download uses unencrypted HTTP. Before trusting the certificate, verify its
SHA-256 fingerprint against the one in JARVIS. If you cannot verify it on the
phone, use Download certificate and transfer it securely instead. Installing a
CA changes the phone's trust settings. Remove it when no longer needed.

On iPhone, install the downloaded profile in Settings, then enable full trust
under General > About > Certificate Trust Settings. On Android, install it as a
CA certificate under Settings > Security > Encryption & credentials. Names vary
by device. Return to the desktop QR window, select Certificate installed and
Use HTTPS, then scan the new pairing code. Switching modes disconnects phones.

HTTP remains available for basic pairing and choosing a recorded audio file
where the phone supports it. HTTP traffic is unencrypted. Use trusted Wi-Fi only
and avoid port forwarding. A paired device can control JARVIS with the launcher's
enabled permissions. The normal launcher remains local to the PC. The speaker
toggle enables reply playback where available.

### Private remote voice on iPhone

With Tailscale connected on the PC and iPhone, launch `start_jarvis.ps1 -TailscaleMobile` to bind the paired-phone interface to this PC's verified Tailscale address. Complete the existing phone HTTPS setup and pairing from the dashboard, then open the pairing link on the iPhone. This is an internet voice session using the paired page, not a cellular call. The page must be open and the flow still needs real-device verification.

For optional iPhone alerts, install the ntfy iPhone app and enable notifications. Run `python -B jarvis_remote_alert.py setup` on the PC, and subscribe to the displayed private topic in the app. Do not share the topic. Run `python -B jarvis_remote_alert.py test` to publish a generic test alert. Once configured, a direct request such as "call me" sends that generic alert; tap it and open the paired Jarvis page. Publishing does not confirm delivery, open the page, or establish a call. ntfy.sh receives the notification and the PC's IP address and normally caches the generic message for 12 hours so clients can recover missed messages.

### Outbound phone calling

Outbound phone calling is partially implemented and has not been verified with a real call. The normal graphical runtime does not start the call service, and the browser microphone is not connected to the outbound call. The local webhook does not yet authenticate provider requests and must not be exposed publicly.

- **Allowlist & confirmation**: Dialing is restricted to your configured number (`JARVIS_PHONE_MY_NUMBER` or `my_number` in `~/.jarvis-local/phone.json`) and any numbers in `JARVIS_PHONE_ALLOWLIST` / `allowed_numbers`. Calls require explicit confirmation (`confirmed=true`) before dialing.
- **Credentials**: Store Twilio credentials in the OS keyring (`jarvis-local-phone`) or environment variables (`JARVIS_TWILIO_ACCOUNT_SID`, `JARVIS_TWILIO_AUTH_TOKEN`, `JARVIS_TWILIO_FROM_NUMBER`, `JARVIS_TWILIO_TWIML_URL`). Never put credentials in source or logs.
- **Audio & echo control**: `jarvis_phone.py` converts between 16 kHz mono float32 audio and 8 kHz G.711 mu-law, and uses a half-duplex echo gate so JARVIS's own TTS playback is not transcribed as caller speech. `TwilioMediaStreamBridge` and `CallManager.attach_media_stream` bridge Twilio Media Streams JSON events into `CallSession.run_turn_loop`.
- **Live microphone pass-through**: The call manager contains audio forwarding methods, but microphone capture and speaker playback are not connected to the live UI. Do not treat the tool as a working live microphone feature.

## V28 window and file access updates

Floating windows remember their last dragged or keyboard-adjusted position
per workspace in the browser. Use the conversation button in the chat window
to search saved conversations by title or message text. The speaker button
on the main dock mutes or unmutes Jarvis. Microphone and voice settings are
available from the gear beside it.

The PowerShell launcher enables system-wide read access. Jarvis can inspect
accessible absolute paths, ignored directories, and other drives. Credential
file names remain restricted. Directory scans have time and count limits,
and links are not followed recursively. Use list_files with offset to page through directories, and find_files with include_ignored=1 to search ignored folders. Large text files support bounded line previews. Writes through file tools remain
inside the selected workspace. OS permissions still apply. PDF text needs
pypdf, PyPDF2 or pdftotext. Image text needs Tesseract. Office previews support
DOCX, PPTX and XLSX. Use system_info to list available drives.

An unqualified request to make a dashboard creates a local interactive
workspace snapshot without a model round trip. Specify the subject to ask
for a custom dashboard. The normal verifier runs when configured. The
snapshot shows file counts, sizes, types and recent files.


Jarvis runs the installed LocalAI model and opens a local command interface.
The optional voice pack adds local English speech recognition, wake detection and
Kokoro speech with selectable female voices.

## V28 reliability follow-up

Coding tasks retain up to two recent workspace source windows when context is
compacted, within the available context budget. A repeated read can return the
current source again. File revisions are checked before reuse, and changed files
are read again. The cache is limited to the current process and excludes external
paths. Existing repeat limits still apply.

Voice sessions record endpoint timing, level estimates, resume counts and health
in `audio-diagnostics.jsonl` beside `operations.jsonl` in the workspace state
folder. The log excludes audio and transcripts. It rotates at 256 KiB, retaining
one previous file. Failed writes to the diagnostic log do not interrupt listening.

To check repeated recognition with installed local models and synthetic speech,
run the following from the repository. This check does not open the microphone.

~~~powershell
& "E:\LocalAI\jarvis-voice\venv\Scripts\python.exe" -B jarvis_voice_session_check.py --assets "E:\LocalAI\jarvis-voice"
~~~

The check covers a wake request, a follow-up and another wake request. It does
not verify recognition of your own voice or room noise. Use
`python jarvis.py --check-microphone` for an input signal check.

Validation on 2026-12-19 ran 198 JARVIS tests with 14 skipped. Browser checks
covered the conversation picker, window position restoration, mute and audio
settings. Two three-second microphone probes had no dropped frames or overflows.
The synthetic speech check passed all three sessions. A local-model coding task
edited a disposable file and passed its verifier. Recognition of the user's own
speech in room noise and performance on larger coding tasks still need live checks.
The broader test suite was not rerun for this follow-up.

## V27 live dashboard and coding workflow

The floating Live dashboard opens when a task starts. It shows the current
action, elapsed time, decode rate, model and tool call counts, time by activity,
and the latest major update. It keeps one current action and one milestone.
Close it at any time and reopen it from the window menu. The Activity window
still provides paged milestone history. The rate shows the last available
sample when generation is between tokens.

Coding tasks now collect a small batch of additional current source after
several discovery calls. The agent temporarily focuses on edits and exact
reads, periodically reopening broad search for another part of the project.
For JARVIS dashboard and latency changes in its own checkout, it loads
focused UI and agent source directly and skips the full repository index.
Discovery turns use a smaller output budget. A length-limited response retries
with the larger budget. Repeated discovery without changes can stop with a
checkpoint after 12 calls when few distinct files were read. Complex work can
continue after reading more distinct files or making changes.

The time bar uses observed phase durations and does not estimate percent done.
The change reduces avoidable model turns. Actual throughput still depends on
the local model, runtime and hardware.

## V25 research and email

An explicit request to email recent news to one address runs a bounded search,
checks dated sources, drafts the email and opens the existing approval dialog.
The Command page shows when an external action needs approval. The send only
runs after approval. If a send loses its response, JARVIS asks you to check
Sent before retrying. Resuming an uncertain send never sends it again.

Follow-ups such as `continue my last prompt` can reuse the original news and
email request in the same chat. An interrupted prior attempt is flagged in
the approval details. Existing checkpoints from earlier versions retain the
normal resume checks.

## V24 chat history and context

The Command page has a chat selector and a New chat button. Each workspace
keeps its chats in its state directory in `chats.sqlite3`. Select an earlier
chat to read it or continue it. Load older messages to page through long chats.
Existing user and answer events from `operations.jsonl` are imported once into
Earlier conversations. Old logs have no chat IDs, so they share one imported chat.
The console supports `/chats`, `/chat <id>` and `/new`.

The model receives the selected chat's recent exchanges in order. For long
chats, the context builder also includes bounded excerpts from older exchanges.
It searches older requests and answers for terms from the current request.
The agent checks the model token budget and drops optional history or source
when needed. The complete saved chat remains available in the interface.

By default, `--context-size auto` requests 16,384 tokens. If the runtime reports
an allocation failure during startup, it retries with 8,192 tokens. Select a
size explicitly with `--context-size 8192`, `16384` or `32768`. Larger windows
can use more memory and increase prompt processing time. The Monitor page
shows the requested context size for the running server.

## V23 performance and research

JARVIS selects tools for the request, batches related source reads and web searches,
and limits repeated research. It retains collected sources for a final answer when
research stalls. Coding tasks count changes and completed plan steps as progress.
Slot snapshots are coalesced and the profile distinguishes them from native disk
cache. See [performance notes](JARVIS-PERFORMANCE.md) for measurements and tuning.

## V22 coding and recording

Use **Record manually** in the audio panel when wake detection misses speech.
Speak after the panel shows listening, then select **Finish now**. The recording
includes quiet speech and its tail. Wake listening resumes after the task.
Automatic listening also checks missed wake candidates with Whisper and retries
after voice host errors. Background speech can still trigger detection.

JARVIS can write and test code in the selected workspace. Avoid `--read-only`
when asking it to change files. Use `--allow-commands` to run project tools.
To add a reusable tool, create a Python script that reads a JSON object from
standard input and prints its result. Register it in `.jarvis-tools.json`.

~~~json
{"example":{"script":"tools/example.py","description":"Example tool"}}
~~~

The `list_workspace_tools` and `run_workspace_tool` actions discover and run
registered scripts. They require command permission and execute with your
account privileges. JARVIS stops repeated unchanged source reads and asks the
model to make concrete changes when a coding request receives a prose refusal.

## V21 speech endpoint repair

The listener requires sustained speech evidence before extending a recording.
Isolated noise spikes no longer restart final transcription. A single final
decoder keeps only the latest pending utterance. Follow-up listening stays
armed after empty transcriptions and errors. The capture limit is 60 seconds.
Use the microphone check to confirm the selected input device.

## V20 continuous listening and live workspace

Listening stays armed through pauses. The microphone remains connected while
Whisper finalizes a command. If speech resumes during finalization, JARVIS keeps
the same recording and decodes it again. Silero and an adaptive level gate
reject many background sounds. They do not identify a particular speaker.
Without Silero, endpointing uses audio level alone.

The Command page shows current activity and a separate, persistent list of
major updates. File changes, checks, plans, research and task outcomes are
recorded in the workspace state directory. The full operational log stays in
operations.jsonl. Live activity, source, preview and desktop views open as
draggable windows during a task. Close a view to move it to the restore dock.
All live windows close when the task finishes.

JARVIS scans known LocalAI model, runtime and voice directories and tools on
PATH in the background. It saves system-inventory.json in the workspace state
directory and refreshes it after 24 hours. Use system_inventory with refresh=1
for an immediate rescan. find_installed searches the cached paths, packages
and models. The scan reads metadata only and skips credentials and documents.

New tools include read_files, project_outline, system_inventory, find_installed,
git_status and workspace_diff. Local command execution and web access remain
available through the existing startup options.

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web
python -m unittest discover -s . -p "test_jarvis*.py" -q
~~~

Use --allow-desktop when you want desktop controls. Use --check-microphone to
check the input device. Speaker separation depends on microphone placement
and room noise. A microphone test with your actual voice is still useful.

## V19 speech and task limits

The microphone stays open across turns. Its meter updates independently of
transcription. The local Silero detector separates speech from many kinds of
background noise. It does not identify the speaker. If the detector cannot load,
capture falls back to the level-based endpoint.

Commands retain pre-roll and a short trailing pause. A phrase ending in a
continuation word gets one bounded opportunity to continue. The final pass uses
the full captured utterance. Check the microphone with

~~~powershell
python jarvis.py --check-microphone
~~~

Simple greetings and explicit version-file inventories run without model
inference. New tools include find_files, file_info and git_history. File searches
have a time limit. Repeated empty searches stop after four attempts. Task windows
share one wall-time budget and respect --rounds and --steps. A stopped task keeps
its checkpoint. The default manual thermal mode leaves GPU cutoff and cooldown
to the operating system and GPU driver. Use --thermal-mode guarded to opt in to
application temperature limits.

RAM cache sizing uses available memory and keeps a reserve. The runtime can save
slot snapshots to the configured cache directory when it supports slot saving.
The monitor reports whether snapshots were saved or restored.

Run the focused checks with

~~~powershell
python -m unittest test_jarvis_v19 test_jarvis_audio test_jarvis_v16 test_jarvis_v18
~~~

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

Tasks can continue across bounded inference windows. The supervisor saves
checkpoints and reconnects a limited number of times after inference failures.
Stop and save pauses the task. Resume it in Command, or use
the same workspace and permissions from PowerShell.

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web --resume
~~~

A running task resumes after a service restart when its permissions match.
An interrupted tool operation is not replayed automatically. The agent checks
current evidence before taking another action. Use Discard in Command to release
a saved task.
The checkpoint stays on disk for inspection. A task without new evidence stops
after two windows.



The local React command center includes a live task trace, live project previews,
a microphone signal meter, and a Monitor tab. Monitor shows CPU, memory, disk,
NVIDIA GPU utilization, temperature, VRAM, power and clocks where available.
Files opens a bounded workspace index and text viewer. Git history opens recent
commits and changed-file summaries. Telemetry stays on the local machine.

Decode speed, prefill speed and request throughput are separate readings.
A tilde marks estimated streaming speed. Server-reported timing replaces the
estimate when available. Completed requests append timing counters to
`speed-metrics.jsonl` beside the workspace's `operations.jsonl` in the local
JARVIS state directory. The speed log omits prompts and responses and records
whether decode speed was estimated. The profile panel lists the actual requested model,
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

### SSD lookup experiment

The native lookup cache can save token statistics to the SSD and reload them
when the server starts. It still uses memory during inference. The default
JARVIS configuration keeps the faster measured prompt lookup mode on this PC.
The separate experiment compares that mode with cold and saved lookup caches.
Close JARVIS and other model servers first, then run

~~~powershell
Set-Location E:\workspace\jarvis-freefall
python -B .\jarvis_ssd_lookup_probe.py
~~~

The experiment runs several requests with a GPU temperature cutoff of 85 C.
Results and server logs are saved in a new `E:\LocalAI\jarvis-state\ssd-lookup-probe-*`
folder. Cache files are saved under `E:\LocalAI\jarvis-cache\ssd-lookup-probes`.
The experiment may stop early if the GPU is too hot or monitoring fails.
The files contain token-derived data, so keep them private. Normal JARVIS startup
remains `.\start_jarvis.ps1` from the project folder.

### Speed and accuracy checks

JARVIS answers explicit arithmetic expressions using its exact calculator.
Decimals are read from the original text to preserve their precision.

The automatic workspace verifier reports exit code 3 when it only has static
checks or cannot find associated tests for all changed files. The task remains
unverified in that case. Standalone apps can still be verified by their browser
interaction checks. Associated unit tests are selected by imports, so their
passing does not establish complete code coverage.

To compare actual model outputs and browser interactions, close JARVIS and run

~~~powershell
Set-Location E:\workspace\jarvis-freefall
python -B .\jarvis_quality_probe.py --runs 2
~~~

The probe records each response, timing and correctness result in
`E:\LocalAI\jarvis-state\quality-probe-*`. It uses the GPU temperature guard
and may wait for cooling. Node.js, the JARVIS web dependencies and Chrome or
Edge are required for the browser check.

### Reusing verified apps

JARVIS saves up to eight browser-verified standalone apps in the workspace's
local state. An identical request can reuse its saved HTML and browser plan.
JARVIS reruns the browser checks before saving a new copy. Supplied checks
take precedence. If the saved app fails, JARVIS builds a fresh draft. The
saved source and request text stay in the local state directory.

To disable this feature for a PowerShell session, set
`$env:JARVIS_APP_MEMORY='0'` before starting JARVIS.
The feature applies to identical standalone browser app requests. New code and
prose still depend on the model's measured generation speed.

The opt-in lookup experiment compares cold and warmed prediction pools.
After closing JARVIS and other model servers, run

~~~powershell
Set-Location E:\workspace\jarvis-freefall
python -B .\jarvis_lookup_tuning_probe.py
python -B .\jarvis_lookup_tuning_probe.py --suite edits --modes default_cold short_cold
python -B .\jarvis_lookup_tuning_probe.py --suite edits --modes default_cold long_cold extended_cold
~~~

The long modes use larger batches to fit their draft tokens. In the local
measurements they gave no consistent gain, so normal startup retains
the original settings.

Each run writes timings, output samples and server logs under
`E:\LocalAI\jarvis-state\lookup-tuning-*`. The GPU cutoff is 85 C.
The app reference experiment can be repeated with a related color-contrast
reference using

~~~powershell
python -B .\jarvis_app_reuse_probe.py --reference E:\LocalAI\jarvis-apps\app-90d5fcc0\index.html --tasks aaa --repair
python -B .\jarvis_app_reuse_probe.py --reference E:\LocalAI\jarvis-apps\app-90d5fcc0\index.html --integration
~~~

The first command tests a related reference and logs browser results and
repairs. Results vary by how much code the new request can reuse. The second
command tests exact reuse in an isolated workspace without loading the model.

The separate draft-model experiment uses the locally downloaded
Qwen3.5-0.8B Q4_K_M file in E:\LocalAI\models\speculative-draft.
Close JARVIS and run

~~~powershell
python -B .\jarvis_draft_probe.py
~~~

It compares the current MTP setup with GPU and CPU draft-model modes and saves
logs under E:\LocalAI\jarvis-state\draft-probe-*. It checks the downloaded
model's SHA-256 before running. The normal launcher continues using MTP.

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

## V26 floating workspace and mail

The command center opens with an animated orange orb and a bottom message bar.
Click the orb to toggle the current chat. The window menu opens the monitor,
activity, capabilities, voice and workspace panels. Drag window headers to move
them, use the close button to dismiss them, or focus a header and use arrow keys.
Voice input and new tasks open the current chat. Diagnostic windows stay closed
until selected. Requested visualizations open their own windows.

The `show_visual` tool supports `bar` and `line` charts with a `data_json`
object containing matching `labels` and `values` arrays. It also displays
workspace PDFs, HTML and supported images with `kind: document` and a relative
`path`. PDFs support up to 30 MiB, HTML up to 8 MiB and images up to 3 MB.
HTML previews run in a restricted frame.
With workspace writes enabled, `kind: pdf` creates a new PDF at a relative
path from `data_json` containing a `text` field, then opens it. The built-in
PDF writer supports Western text. Use HTML for other scripts.

`send_email` accepts an optional `attachments` array of workspace-relative
file paths. `reply_email` accepts a message ID or a Gmail thread ID, a body,
and optional attachments. Select the provider when multiple accounts can send.
The reply tool resolves the recipient before browser approval. Approval shows
attachment sizes and hashes, and the tool checks for file changes before sending.
Gmail supports up to 8 MiB of attachments per message. Outlook supports up to
2,560,000 bytes per message. Sending still requires a connected account with
send permission. Replies require read permission for the target message.

## Running scripts and dashboards

The default launcher enables command execution. Ask JARVIS to run a workspace
script and show its dashboard. The `run_project` tool executes Python or
JavaScript scripts and can open a generated document in a floating window.
When you send a dashboard request, JARVIS reserves a browser tab and loads it
with the finished dashboard. The report link in chat also works if the browser
blocks the tab. A standalone dashboard request finishes as soon as the output
is available. Explicitly requested checks still run.
For dashboard requests it can also detect newly generated HTML. Failures return
the process output so JARVIS can fix the source and retry.

For chart data already in a workspace file, say `Build a dashboard from metrics.json`.
JARVIS renders the report directly, without generating frontend code or calling
the model. The JSON format is:

```json
{"charts":[{"title":"Latency","labels":["Mon","Tue"],"values":[12,18],"unit":"ms"}],"source":"Service logs"}
```

Reports support up to six line or bar charts and include chart selection,
summary values, and a filterable table.

For a custom design, describe the layout and interactions you want and ask
JARVIS to save a reusable HTML template. For example, ask it to create an
incident dashboard with service cards and a status filter from `workload.json`
and save the template as `incident-template.html`. Edit the data and ask
`Build a dashboard from workload.json using incident-template.html` to render
the same layout with the new values. This refresh runs without a model call.
Ask JARVIS to edit the template when you want to change how the page looks
or works.

For an interactive app, ask JARVIS to build a standalone browser app and open
it in a new tab. Describe the inputs, interactions, and visual design. JARVIS
can generate an HTML entry file with inline CSS and JavaScript. It plans browser
checks, runs them in an isolated browser, and uses failures to try up to two
model repairs. New standalone apps can use this path in an existing workspace
because each is written to a new directory. Existing projects and requests for
backends or publishing still use the workspace tools. Browser diagnostics identify
JavaScript syntax errors and show observed values for failed checks. A proven
decimal separator mismatch, double-scaled percentage, or missing integer
rounding can be corrected without a model call when the observed values and
source expression agree.
JARVIS runs independent cases in separate browser contexts in parallel, reuses
the same checks after each repair, and opens the preview tab only when they pass.
Checks can read form input values as well as rendered text. Include example inputs and exact expected outcomes in your
request. The browser checks use Node.js and Chrome or Edge. Install the web
dependencies with `npm.cmd --prefix jarvis-web ci` if they are missing.
You can open a generated `index.html` directly in a browser. Apps that require a
server or external assets need their own runtime verification.

### Checking workspace browser apps

For a local HTML app, save interaction checks beside the page as
`index.browser.json` for `index.html`. Each case starts in a fresh browser and
must include an action and an outcome assertion. For example,

```json
[["Submit updates the result", [["click", "#submit"], ["text", "#result", "Saved"]]]]
```

Run `python .\jarvis_verify.py --workspace . --changed index.html` from the
workspace. Exit code 0 means the selected checks passed, 1 means a check failed,
and 3 means some behavior remains unverified. Include the app's actual file paths
when checking another project. JARVIS also checks pages that reference changed
local scripts and styles. Browser checks cover only the cases listed. Server
features and external services need their own checks.

JARVIS saves browser checks beside generated apps and reuses them when asked to
test the app again. A standard Minesweeper game with a UI uses the included
tested example and checks it before opening. Custom designs and rules use the
app generation and repair process.

To play the repaired Minesweeper locally, run
`python .\jarvis-games\minesweeper.py` or open
`jarvis-games\minesweeper.html` in a browser. Run its logic tests with
`node --test .\jarvis-games\minesweeper.test.cjs`.

The stock example saves a self-contained dashboard using the latest available
daily closes. Refresh it by running the script again. Network access and the
`yfinance` package are required in the selected Python environment.

~~~powershell
Set-Location E:\workspace\jarvis-freefall
py -3.11 .\stock_dashboard.py --show
~~~

## Phone conversation latency

The paired phone sends each recorded utterance to the PC for local Whisper
transcription. The PC executes the request and synthesizes the reply for
playback on the phone. Opening the secure phone page warms the local audio
workers in the background. End-of-speech detection waits about 720 ms of
silence. Replies are synthesized in short chunks and the next chunk is prepared
while the current one plays. The orb stays in place as its strands pulse during
speech. Keep the phone page open for voice conversations.

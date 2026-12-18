# Jarvis local assistant

Jarvis runs the installed LocalAI model and opens a local command interface.
The optional neural voice pack adds local English speech recognition and a
British female Piper voice called Cori.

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

Click Talk for local push-to-talk when the neural pack is installed. This
turns off wake listening. Click Enable wake word to resume it. The interface
shows the microphone signal, recognized requests, current model stage,
elapsed time, tool calls and expandable tool results. Speak replies controls
optional voice-request replies and starts off. Typed requests stay silent.
Starting a new request cancels pending browser playback. Browser speech is available as a fallback when the pack is
missing, and may send audio or text to the browser provider.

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

The speech engine uses Piper and faster-whisper. The recognition model is
Systran/faster-whisper-base.en.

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

A task has a soft 10-minute budget and up to 3 rounds by default. Adjust
--budget-min, --steps and --rounds if needed. The model can stop with an
incomplete result. A passing verifier only covers the checks it ran.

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

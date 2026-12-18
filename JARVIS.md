# Jarvis local assistant

Jarvis keeps the installed winning model loaded across requests. It uses the
existing LocalAI runtime and requires no new Python packages. The Windows
voice host uses installed System.Speech recognition and synthesis.

## Start in your browser

Stop any previous Jarvis session with Ctrl+C. From the harness checkout in PowerShell

~~~powershell
git pull --ff-only
python jarvis.py --workspace . --allow-commands --allow-web
~~~

Jarvis opens the local browser interface at http://127.0.0.1:8765/ . The terminal
prints the URL if the browser does not open. The page stays available while the
model loads. Replace the dot with the project directory Jarvis should work on.
The runtime root defaults to E:\LocalAI. Set --root if yours differs.

The interface shows model status, voice status, recognized requests, answers,
and tool activity. Type a request and press Enter, or click Talk and allow
microphone access. Browser speech may send audio or reply text to the browser
provider. Chrome and Edge support varies by installation and settings.

Windows wake-word listening starts automatically when available. Say
"Jarvis," wait for "Yes?", then speak your request. Jarvis confirms the
recognized command, runs the task, and speaks the answer. The interface
shows the recognized words. Click Turn off wake word to stop Windows
listening. Talk switches off Windows listening before starting the browser
microphone. Speak replies controls spoken answers.

The UI binds only to the local computer. To choose another port or skip
automatic browser opening

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web --ui-port 8766 --no-open
~~~

Use --no-voice to start without Windows wake-word listening. Use --console
for the older console voice interface, or --text for typed console input.
Press Ctrl+C in PowerShell to stop Jarvis.

The earlier project planning and approval interface remains available with
python jarvis_projects.py. It uses the separate project workflow.

The PowerShell launcher opens the same browser interface

~~~powershell
.\start_jarvis.ps1 -Workspace .
~~~

The launcher enables terminal commands and public web access. Commands run
with your account privileges and can access paths outside the workspace.
Configured MCP tools can also perform external actions.

## Voice setup

Check the Windows speech host without loading the model

~~~powershell
python jarvis.py --check-voice
~~~

If Windows listening is unavailable, check the Activity panel for the error.
Install the Windows Speech language feature for your language in Windows
Settings. Check desktop microphone access and the default microphone and
speaker. Try an installed culture with --culture en-US. Use --voice-name
to select an installed speech voice.

The Talk button uses browser speech recognition and requires microphone
permission. If recognition is unavailable, use Windows wake-word listening
or type your request. Use --voice-required to exit when Windows voice fails.

## Tools and verification

Workspace tools list, search, read, edit and create files. Arithmetic, local
notes and system information are available too. --allow-commands enables
argv-based commands. --allow-web enables public web search and page reads.
These flags are off when starting jarvis.py directly without them.

Jarvis detects common Python unittest or configured pytest projects and runs
their checks after changes. To choose a verifier, use --verify-python with a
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

Windows speech and the GPU runtime require validation on your machine. The
local automated tests exercise the voice protocol, tool loop and stdio MCP
client with controlled inputs.

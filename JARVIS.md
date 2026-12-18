# Jarvis local assistant

Jarvis keeps the installed winning model loaded across requests. It uses the
existing LocalAI runtime and requires no new Python packages. The Windows
voice host uses installed System.Speech recognition and synthesis.

## Start

From the harness checkout in PowerShell

~~~powershell
git pull --ff-only
python jarvis.py --workspace . --allow-commands --allow-web
~~~

Replace the dot with the project directory you want Jarvis to work in. The
runtime root defaults to E:\LocalAI. Set --root if yours differs.

Say “Jarvis,” pause, then speak your request. Jarvis reads its reply aloud.
Say “Jarvis,” pause, then “stop listening” to exit. Ctrl+C also stops the
session. While a task is running or Jarvis is speaking, the microphone is not
listening for wake words.

The PowerShell launcher offers the same full-tool mode

~~~powershell
.\start_jarvis.ps1 -Workspace .
~~~

The launcher enables terminal commands and public web access. These commands
run with your account privileges. Choose a project directory you trust.
Commands can access paths outside the workspace. Configured MCP tools can
also perform external actions.

## Voice setup

Check the speech host without loading the model

~~~powershell
python jarvis.py --check-voice
~~~

If speech is unavailable, install the Windows Speech language feature for your
language in Windows Settings. Check that desktop apps have microphone access
and that the default microphone and speaker work. Try an installed culture
with --culture en-US. Use --voice-name to select an installed speech voice.

Jarvis switches to typed input if speech cannot start. To require speech,
add --voice-required. For a typed session

~~~powershell
python jarvis.py --workspace . --allow-commands --allow-web --text
~~~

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

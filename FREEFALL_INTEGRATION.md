# JARVIS and Freefall

Start the integrated desktop version in PowerShell.

```powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1
```

Say “Hey Jarvis, turn on Freefall.” Continue speaking without repeating the wake
phrase. Say “Freefall off” to return to normal JARVIS mode. Say “voice on” or
“voice off” to change spoken replies. Text replies appear in the floating window.
The window shows responses and action approvals. It never shows a live transcript.
Drag its title to move it. Close the window to hide it until the next response.
Right-click the title to quit JARVIS. Ctrl+C in its terminal also stops it.

Freefall can interact with the screen while enabled. Its safety gate can ask for
approval in the floating window. Say “yes” or “no” while an approval is pending,
or use the buttons. Press Escape twice within one second to stop Freefall input.
JARVIS keeps listening for mode commands while Freefall runs.

The local Qwen model and its vision projector are loaded once by JARVIS. The
screen agent and normal JARVIS requests share that server. Startup selects free
local ports and reduces GPU layers when memory is occupied. It can fall back to
CPU, which is slower. Stop an older JARVIS instance before the first start of
this revision so both versions do not listen to the microphone. No model download
is performed here.

Use `-Dashboard` to open the browser dashboard. Use `-NoFreefall` to start the
original JARVIS model and interface. Set `-Workspace` to select a different project.
The default data directory is `E:\workspace\jarvis-data`. Use `-Data` to change it.
Keep the data directory outside the selected workspace.

## Source and updates

This working copy retains the JARVIS Git history and remote. Integration changes
live on `jarvis-freefall-integration`. The original JARVIS and Freefall checkouts
remain untouched. The Freefall worker imports the upstream checkout at
`E:\freefall\src`. Set `JARVIS_FREEFALL_CHECKOUT` to use another checkout and
`JARVIS_FREEFALL_PYTHON` to select a Python with its dependencies installed.
The tested Freefall revision was `67d3757`.

To bring in JARVIS updates, fetch and merge the upstream branch from this copy.
Resolve any conflicts and run the tests before restarting.

```powershell
Set-Location E:\workspace\jarvis-freefall
git fetch origin
git merge origin/jarvis-stabilization
python -B -m unittest test_jarvis_freefall test_jarvis_audio test_jarvis_ui
```

Freefall changes can be updated independently with `git -C E:\freefall pull --ff-only`.
The optional upstream smoke test uses a synthetic screen and a local fake model.
Run it with the Python environment used by the Freefall worker.

```powershell
$env:JARVIS_TEST_FREEFALL_UPSTREAM = '1'
try { python -B -m unittest test_jarvis_freefall_upstream }
finally { Remove-Item Env:JARVIS_TEST_FREEFALL_UPSTREAM }
```

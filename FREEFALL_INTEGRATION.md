# JARVIS and Freefall

Start the integrated desktop version in PowerShell.

```powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1
```

Say “Hey Jarvis, turn on Freefall.” A transparent, borderless text overlay
appears with a blue activation animation and conversation listening starts.
The assistant is still named Jarvis. You can say “Jarvis” or “Hey Jarvis” in
conversation mode. If the microphone is muted, unmute it from the overlay menu.
Speak directly for subsequent turns. Normal JARVIS mode does not show an overlay.
Say “Freefall off” to return to wake-word listening. Say “voice on” or “voice off”
to change spoken replies. The default is text only. Say “mute microphone” to
mute input. Right-click the text to unmute the microphone or change voice output.
A muted microphone cannot hear an unmute command.

The overlay shows responses and action approvals without a title, frame, or
transcript. Drag the text to move it. Scroll over long responses to read more.
Right-click to approve or deny an action, or say “yes” or “no”.
Ctrl+C in the terminal stops JARVIS.

Use Stop in the command center or the overlay menu to cancel a task. You can
submit a new prompt while the previous task shuts down. Stop clears the resume
request and leaves changes already made to your files in place.

Freefall can interact with the screen while enabled. Its safety gate can ask for
approval in the text overlay. Say “yes” or “no” while an approval is pending,
or right-click to decide. Press Escape twice within one second to stop Freefall input.
JARVIS keeps listening for mode commands while Freefall runs in text mode.
Requests queue in order while the screen agent is working. When spoken replies
are enabled, listening pauses during playback to avoid hearing the speakers.

JARVIS loads its standard Qwen3.5 4B MTP model once. Freefall adds the vision
projector to that server. Both modes use the same 99 requested GPU layers, MTP
depth, prompt lookup, context settings and cache profile. The projector runs
on CPU to leave GPU memory for Qwen. The screen agent and normal JARVIS share
one model slot and the same saved chat history. Switching to Freefall stops any
normal task. Model requests are serialized across workers.

Startup selects free local ports. Auto context tries 16384 tokens, then 8192
if allocation fails. GPU layers stay at the requested value. Use
`-GpuLayers 80` to request fewer layers if the model does not fit. Close older
JARVIS instances before starting this revision so they do not compete for the
microphone or GPU.

Wake detection retains audio from before the wake event, including commands
spoken in the same breath. The recognizer uses one final Parakeet pass per
accepted utterance. Unrelated speech does not normally trigger a Parakeet pass.
The control parser accepts the observed Parakeet spelling “freeful” for
Freefall. An incomplete “turn on” or “turn off” still asks for clarification.

Conversational questions use a short prompt. Coding tasks that name workspace
files read those files first. Other coding tasks reuse the repository index
when accessible file contents are unchanged. Changing files invalidates it.
Model prefill can still take time for large tasks and screen images.
For faster screen analysis, set `$env:JARVIS_FREEFALL_MAX_EDGE = '768'` before
starting JARVIS. The default is 1280 for contexts above 4096 tokens. Larger
images can help with small text. Supported values range from 512 to 1280.

Desktop and paired phone transcription use NVIDIA Parakeet TDT 0.6B v3 through
sherpa-onnx. The launcher installs the pinned CPU int8 runtime and downloads
about 671 MB of model files on first start. Files are verified with SHA-256
before use and stored in `E:\workspace\jarvis-parakeet`. Set
`JARVIS_PARAKEET_HOME` to change the location. Setup requires internet access.
The runtime stays separate from the original JARVIS voice environment and
leaves the Freefall checkout unchanged. Speech recognition runs locally.

To install separately, run the following in PowerShell.

```powershell
Set-Location E:\workspace\jarvis-freefall
& E:\LocalAI\jarvis-voice\venv\Scripts\python.exe -B .\install_jarvis_parakeet.py
```

The Freefall worker uses the upstream screen agent, safety gate, and input
monitor with local Qwen. The speech flow uses local turn-based recognition and
optional speech synthesis. Upstream's provider-specific realtime audio service
requires a compatible realtime model, which local Qwen does not provide.

Use `-Dashboard` to open the browser dashboard. Use `-NoFreefall` to start the
standard JARVIS interface without Freefall. Set `-Workspace` to select a different project.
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

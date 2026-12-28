# JARVIS Freefall mode

Start JARVIS from PowerShell.

~~~powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1
~~~

The command center opens in your browser. Say “Hey Jarvis, turn on Freefall”
or type “run Freefall.” The interface turns blue and the microphone enters
continuous conversation mode. Say “Freefall off” to return to the orange
interface. Desktop replies appear in a translucent, draggable JARVIS window in
both modes. Scroll long replies, click the × to hide the current reply, or
right-click for microphone and speech controls. Phone replies stay on the phone.
Spoken replies turn on when Freefall is activated unless
you have explicitly muted them. Closing JARVIS leaves the browser showing a dark red orb
until the connection returns.

Use `-NoDashboard` to suppress opening the browser. Use `-NoFreefall` to
start the standard interface without Freefall. K2 is available for text-only
JARVIS with `-NoFreefall -K2`. Freefall currently requires the Qwen vision
projector.

JARVIS and Freefall share one Qwen server and model slot. Activating Freefall
stops a normal task. Freefall releases the model between planning turns so other
requests can run. Desktop actions are serialized to protect the shared screen. The server
loads Qwen and its vision projector at startup, retaining the same GPU layer,
MTP, prompt lookup and cache settings. The projector runs on the CPU.

Ordinary conversation now streams directly from Qwen without a screenshot.
Explicit screen questions use one image at 640 pixels. Screen actions use the
planner at 640 pixels, or 512 for simple pointer moves. The planner stops after
90 seconds or five turns. The first sentence of a streamed answer can be spoken
while the remaining text generates.

## Tasks and follow-ups

Freefall filters likely background conversation using the words it hears. Say
“Jarvis” to address it explicitly when a request is ambiguous. This filter does
not identify speakers, so occasional false matches remain possible.

- “Make it blue” or “Instead open YouTube” changes the current task.
- “After that, open GitHub” queues a task. Unmarked requests received while
  busy also join the queue.
- “In parallel, explain this error” starts a background task. Up to two
  background tasks can run. They share the model and desktop with the main task.
- “What is the status?” reports progress. “Stop the current task” or the
  **Stop current task** button stops the foreground task and pauses the queue.
  Freefall remains on. Use **Resume queue** to continue queued tasks.
- Open **Tasks** beside the command box to see, stop, or remove individual
  background and queued tasks.

Simple website requests open directly in the default browser. A YouTube video
request selects a public video and opens its watch page once. Browser playback
depends on the browser's autoplay settings. Freefall records task lifecycle
events in `state\freefall\task-events.jsonl`.

For a quick mouse test, say “move my mouse around.” Freefall moves the pointer
in a small circle and returns it to its starting position. “Move my mouse right
100 pixels” and “move the mouse to 500, 300” also work. Movement stops when you
click, scroll, press a key, or move the pointer away from its expected path.
This allows Remote Desktop to report JARVIS's own movement without cancelling it.
“Move my mouse across the screen” moves to the opposite side of the current
display. Read-only sessions cannot move the pointer.

Desktop replies and the browser orb show token speed during generation. A `~`
marks a rate estimated from streaming timing. The browser shows the last rate
when idle. Phone layouts keep the token display hidden. Freefall records mouse
results and denied actions in `state\freefall\action-events.jsonl` and completed
speed measurements in `state\speed-metrics.jsonl`.

Normal wake-word mode and Freefall conversation mode use the same local
Parakeet transcriber. Normal mode also checks the wake phrase before accepting a
command. Missing voice files now produce a setup error instead of silently
switching to Windows speech recognition.

For more detail, set `$env:JARVIS_FREEFALL_MAX_EDGE = '1024'` before starting.
Values from 512 to 1280 override the default screen sizes. Larger images take
longer to process. Remove the override with
`Remove-Item Env:JARVIS_FREEFALL_MAX_EDGE`.

## Source and data

Freefall's MIT-licensed Python source is included in `vendor/freefall` from
revision `67d375713405aab12cea4bc5eadab121d822af71`. Its license is included
there. The original checkout remains untouched. The optional
`JARVIS_FREEFALL_CHECKOUT` and `JARVIS_FREEFALL_PYTHON` environment variables
can override the bundled source and worker interpreter.

The launcher retains the existing `E:\workspace\jarvis-freefall\jarvis-data` state directory
to preserve conversation history. Override it with `-Data <directory>` if
needed. Worker errors are recorded under `state\freefall`.

## Testing

The following checks use generated screen images and do not send desktop input.
Close JARVIS before running the model benchmark.

~~~powershell
$python = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
& $python -B -m unittest test_jarvis_freefall_tasks test_jarvis_freefall_chat test_jarvis_freefall test_jarvis_freefall_conversation test_jarvis_freefall_overlay
$env:JARVIS_TEST_FREEFALL_UPSTREAM = '1'
try { & $python -B -m unittest test_jarvis_freefall_upstream }
finally { Remove-Item Env:JARVIS_TEST_FREEFALL_UPSTREAM }

$out = "E:\LocalAI\jarvis-state\vision-test-$(Get-Date -Format yyyyMMdd-HHmmss)"
& $python -B jarvis_vision_benchmark.py --output $out --compare-k2

$out = "E:\LocalAI\jarvis-state\freefall-latency-$(Get-Date -Format yyyyMMdd-HHmmss)"
& $python -B jarvis_freefall_latency_probe.py --output $out --voice --planner
~~~

Add `--worker-only` to test the real Freefall worker with a synthetic screen.
The benchmark saves timings and results to a new output directory. It does
not measure microphone quality or prove that every screen action is correct.
The latency probe uses generated speech and a synthetic screen. Its planner
test is a dry run and sends no desktop input.

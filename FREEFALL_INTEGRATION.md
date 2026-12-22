# JARVIS Freefall mode

Start JARVIS from PowerShell.

~~~powershell
Set-Location E:\LocalAI\Local-LLM-Agentic-Harness
.\start_jarvis.ps1
~~~

The command center opens in your browser. Say “Hey Jarvis, turn on Freefall”
or type “run Freefall.” The interface turns blue and the microphone enters
continuous conversation mode. Say “Freefall off” to return to the orange
interface. Right-click the transparent response text to control the microphone
and spoken replies. Closing JARVIS leaves the browser showing a dark red orb
until the connection returns.

Use `-NoDashboard` to suppress opening the browser. Use `-NoFreefall` to
start the standard interface without Freefall. K2 is available for text-only
JARVIS with `-NoFreefall -K2`. Freefall currently requires the Qwen vision
projector.

JARVIS and Freefall share one Qwen server and model slot. Activating Freefall
stops a normal task and gives Freefall exclusive inference access. The server
loads Qwen and its vision projector at startup, retaining the same GPU layer,
MTP, prompt lookup and cache settings. The projector runs on the CPU.

The default screen size is 768 pixels on its longest edge. For faster, less
detailed screen reading, set `$env:JARVIS_FREEFALL_MAX_EDGE = '512'` before
starting. For small text, try `1024` or `1280`. Larger images take longer to
process. Remove the override with `Remove-Item Env:JARVIS_FREEFALL_MAX_EDGE`.

## Source and data

Freefall's MIT-licensed Python source is included in `vendor/freefall` from
revision `67d375713405aab12cea4bc5eadab121d822af71`. Its license is included
there. The original checkout remains untouched. The optional
`JARVIS_FREEFALL_CHECKOUT` and `JARVIS_FREEFALL_PYTHON` environment variables
can override the bundled source and worker interpreter.

The launcher retains the existing `E:\workspace\jarvis-data` state directory
to preserve conversation history. Override it with `-Data <directory>` if
needed. Worker errors are recorded under `state\freefall`.

## Testing

The following checks use generated screen images and do not send desktop input.
Close JARVIS before running the model benchmark.

~~~powershell
$python = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
& $python -B -m unittest test_jarvis_freefall test_jarvis_freefall_conversation test_jarvis_freefall_overlay
$env:JARVIS_TEST_FREEFALL_UPSTREAM = '1'
try { & $python -B -m unittest test_jarvis_freefall_upstream }
finally { Remove-Item Env:JARVIS_TEST_FREEFALL_UPSTREAM }

$out = "E:\LocalAI\jarvis-state\vision-test-$(Get-Date -Format yyyyMMdd-HHmmss)"
& $python -B jarvis_vision_benchmark.py --output $out --compare-k2
~~~

Add `--worker-only` to test the real Freefall worker with a synthetic screen.
The benchmark saves timings and results to a new output directory. It does
not measure microphone quality or prove that every screen action is correct.

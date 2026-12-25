# Project instructions

This checkout is the active JARVIS + Freefall workspace. Keep the checkout at
`E:\workspace\jarvis-freefall`. Do not move it or edit the separate upstream
checkout at `E:\freefall` unless the user specifically asks.

Before changing code, inspect the latest relevant logs under
`E:\workspace\jarvis-data\state` and follow the failure evidence. Keep JARVIS
and Freefall on the shared local model/runtime path. Avoid adding task-specific
desktop tools when a general orchestration or verification improvement solves
the problem.

Run the CI stages before reporting a change as ready:

```powershell
$python = Join-Path $env:USERPROFILE 'AppData\Local\Programs\Python\Python313\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Python 3.13 was not found.' }
& $python -B jarvis_ci.py static
& $python -B jarvis_ci.py prompts
& $python -B jarvis_ci.py full
```

Always include the PowerShell commands to start JARVIS in the final response
after project work.

```powershell
Set-Location E:\workspace\jarvis-freefall
.\start_jarvis.ps1
```

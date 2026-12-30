param(
    [string]$Workspace = (Get-Location).Path,
    [string]$Root = (Join-Path $PSScriptRoot "jarvis-data"),
    [string]$Model = "",
    [switch]$K2,
    [Nullable[int]]$GpuLayers = $null,
    [ValidateSet("auto", "2048", "4096", "8192", "16384", "32768")]
    [string]$ContextSize = "auto",
    [switch]$Text,
    [switch]$Mobile,
    [string]$MobileAddress = "",
    [switch]$TailscaleMobile,
    [string]$McpConfig = "",
    [switch]$PromptLookup = $true,
    [switch]$NoFreefall,
    [switch]$Dashboard,
    [switch]$NoDashboard,
    [string]$Data = (Join-Path $PSScriptRoot "jarvis-data")
)
$ErrorActionPreference = "Stop"
if ($TailscaleMobile) {
    if ($MobileAddress) { throw "Choose either -TailscaleMobile or -MobileAddress." }
    $tailscale = Get-Command tailscale -ErrorAction Stop
    $MobileAddress = ((& $tailscale.Source ip -4) | Select-Object -First 1)
    if ($LASTEXITCODE -ne 0 -or -not $MobileAddress) {
        throw "Tailscale has no active IPv4 address. Connect Tailscale and try again."
    }
    $MobileAddress = $MobileAddress.Trim()
}
Write-Host "JARVIS source: $PSScriptRoot"
if ($K2) {
    if ($Model) { throw "Choose either -K2 or -Model." }
    $Model = Join-Path $Root "models\experiments\IFM--K2-Horizon-3.7B-GGUF\K2-Horizon-4B-Q4_K_M.gguf"
    if ($null -eq $GpuLayers) { $GpuLayers = 99 }
    if (-not $PSBoundParameters.ContainsKey("ContextSize")) { $ContextSize = "8192" }
}
if ($Model -and -not $NoFreefall) {
    Write-Host "Freefall requires the standard Qwen vision model. Starting standard JARVIS."
    $NoFreefall = $true
}
$arguments = @((Join-Path $PSScriptRoot "jarvis.py"), "--workspace", $Workspace,
    "--root", $Root, "--allow-commands", "--allow-web", "--allow-system-read")
if (-not $NoFreefall -and -not $Text) {
    New-Item -ItemType Directory -Force -Path $Data | Out-Null
    $stateDir = Join-Path $Data "state"
    $cacheDir = Join-Path $Data "cache"
    $wsFull = [System.IO.Path]::GetFullPath($Workspace).TrimEnd('\', '/') + '\'
    $stateFull = [System.IO.Path]::GetFullPath($stateDir).TrimEnd('\', '/') + '\'
    $cacheFull = [System.IO.Path]::GetFullPath($cacheDir).TrimEnd('\', '/') + '\'
    # If launched from E:\workspace\jarvis-freefall itself, jarvis-data lives inside it;
    # give JARVIS its own sibling workspace under jarvis-data\workspace so state & cache stay cleanly outside --workspace.
    if ((-not $PSBoundParameters.ContainsKey("Workspace")) -and ($stateFull.StartsWith($wsFull, [System.StringComparison]::OrdinalIgnoreCase) -or $cacheFull.StartsWith($wsFull, [System.StringComparison]::OrdinalIgnoreCase))) {
        $Workspace = Join-Path $Data "workspace"
        New-Item -ItemType Directory -Force -Path $Workspace | Out-Null
        $wsIdx = [Array]::IndexOf($arguments, "--workspace")
        if ($wsIdx -ge 0 -and ($wsIdx + 1) -lt $arguments.Length) { $arguments[$wsIdx + 1] = $Workspace }
        $wsFull = [System.IO.Path]::GetFullPath($Workspace).TrimEnd('\', '/') + '\'
    }
    if ($cacheFull.StartsWith($wsFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        $localApp = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { [Environment]::GetFolderPath("LocalApplicationData") }
        $cacheDir = Join-Path $localApp "jarvis-freefall\cache"
    }
    if ($stateFull.StartsWith($wsFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        $localApp = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { [Environment]::GetFolderPath("LocalApplicationData") }
        $stateDir = Join-Path $localApp "jarvis-freefall\state"
    }
    $arguments += @("--freefall", "--state", $stateDir, "--ssd-cache-dir", $cacheDir)
}
if ($NoDashboard -and -not $Dashboard) { $arguments += "--no-open" }
if ($Text) { $arguments += "--text" }
if ($Mobile -or $MobileAddress) { $arguments += "--mobile" }
if ($MobileAddress) { $arguments += @("--mobile-address", $MobileAddress) }
if ($McpConfig) { $arguments += @("--mcp-config", $McpConfig) }
if ($Model) { $arguments += @("--model", $Model) }
if ($null -ne $GpuLayers) { $arguments += @("--gpu-layers", $GpuLayers.ToString()) }
if ($PSBoundParameters.ContainsKey("ContextSize") -or $K2 -or (-not $NoFreefall -and -not $Text)) { $arguments += @("--context-size", $ContextSize) }
if ($PSBoundParameters.ContainsKey("PromptLookup") -or $K2) {
    if ($PromptLookup) { $arguments += "--prompt-lookup" }
    else { $arguments += "--no-prompt-lookup" }
}
$previousData = $env:JARVIS_DATA_DIR
$previousSharedKey = $env:JARVIS_SHARED_API_KEY
try {
    if (-not $env:JARVIS_SHARED_API_KEY) {
        $env:JARVIS_SHARED_API_KEY = "orca-qwen-sandbox-local-only-20261225"
    }
    if (-not $Text) {
        $voicePython = Join-Path $Root "jarvis-voice\venv\Scripts\python.exe"
        if (-not (Test-Path -LiteralPath $voicePython)) {
            throw "JARVIS voice environment missing. Run install_jarvis_voice.py for your LocalAI root first."
        }
        & $voicePython -B (Join-Path $PSScriptRoot "install_jarvis_parakeet.py")
        if ($LASTEXITCODE -ne 0) { throw "Parakeet setup failed. Check the error above." }
    }
    if (-not $NoFreefall -and -not $Text) { $env:JARVIS_DATA_DIR = $Data }
    $python = $null
    if (-not $NoFreefall -and -not $Text) {
        $preferred = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"
        if (Test-Path -LiteralPath $preferred) { $python = $preferred }
    }
    if (-not $python) { $python = (Get-Command python -ErrorAction Stop).Source }
    & $python -B @arguments
    $result = $LASTEXITCODE
} finally {
    $env:JARVIS_DATA_DIR = $previousData
    $env:JARVIS_SHARED_API_KEY = $previousSharedKey
}
exit $result

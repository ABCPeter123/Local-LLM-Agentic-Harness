param(
    [string]$Workspace = (Get-Location).Path,
    [string]$Root = "E:\LocalAI",
    [string]$Model = "",
    [switch]$K2,
    [Nullable[int]]$GpuLayers = $null,
    [ValidateSet("auto", "2048", "4096", "8192", "16384", "32768")]
    [string]$ContextSize = "auto",
    [switch]$Text,
    [switch]$Mobile,
    [string]$MobileAddress = "",
    [string]$McpConfig = "",
    [switch]$PromptLookup = $true
)
$ErrorActionPreference = "Stop"
if ($K2) {
    if ($Model) { throw "Choose either -K2 or -Model." }
    $Model = Join-Path $Root "models\experiments\IFM--K2-Horizon-3.7B-GGUF\K2-Horizon-4B-Q4_K_M.gguf"
    if ($null -eq $GpuLayers) { $GpuLayers = 99 }
    if (-not $PSBoundParameters.ContainsKey("ContextSize")) { $ContextSize = "8192" }
}
$arguments = @((Join-Path $PSScriptRoot "jarvis.py"), "--workspace", $Workspace,
    "--root", $Root, "--allow-commands", "--allow-web", "--allow-system-read")
if ($Text) { $arguments += "--text" }
if ($Mobile -or $MobileAddress) { $arguments += "--mobile" }
if ($MobileAddress) { $arguments += @("--mobile-address", $MobileAddress) }
if ($McpConfig) { $arguments += @("--mcp-config", $McpConfig) }
if ($Model) { $arguments += @("--model", $Model) }
if ($null -ne $GpuLayers) { $arguments += @("--gpu-layers", $GpuLayers.ToString()) }
if ($PSBoundParameters.ContainsKey("ContextSize") -or $K2) { $arguments += @("--context-size", $ContextSize) }
if ($PSBoundParameters.ContainsKey("PromptLookup") -or $K2) {
    if ($PromptLookup) { $arguments += "--prompt-lookup" }
    else { $arguments += "--no-prompt-lookup" }
}
& python @arguments
exit $LASTEXITCODE

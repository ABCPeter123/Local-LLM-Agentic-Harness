param(
    [string]$Workspace = (Get-Location).Path,
    [string]$Root = "E:\LocalAI",
    [string]$Model = "",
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
$arguments = @((Join-Path $PSScriptRoot "jarvis.py"), "--workspace", $Workspace,
    "--root", $Root, "--allow-commands", "--allow-web", "--allow-system-read")
if ($Text) { $arguments += "--text" }
if ($Mobile -or $MobileAddress) { $arguments += "--mobile" }
if ($MobileAddress) { $arguments += @("--mobile-address", $MobileAddress) }
if ($McpConfig) { $arguments += @("--mcp-config", $McpConfig) }
if ($Model) { $arguments += @("--model", $Model) }
if ($null -ne $GpuLayers) { $arguments += @("--gpu-layers", $GpuLayers.ToString()) }
if ($PSBoundParameters.ContainsKey("ContextSize")) { $arguments += @("--context-size", $ContextSize) }
if ($PSBoundParameters.ContainsKey("PromptLookup")) {
    if ($PromptLookup) { $arguments += "--prompt-lookup" }
    else { $arguments += "--no-prompt-lookup" }
}
& python @arguments
exit $LASTEXITCODE

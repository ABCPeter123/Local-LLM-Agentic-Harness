param(
    [string]$Workspace = (Get-Location).Path,
    [string]$Root = "E:\LocalAI",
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
if (-not $PromptLookup) { $arguments += "--no-prompt-lookup" }
& python @arguments
exit $LASTEXITCODE

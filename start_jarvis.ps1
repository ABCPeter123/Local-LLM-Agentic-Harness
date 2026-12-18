param(
    [string]$Workspace = (Get-Location).Path,
    [string]$Root = "E:\LocalAI",
    [switch]$Text,
    [string]$McpConfig = ""
)
$ErrorActionPreference = "Stop"
$arguments = @((Join-Path $PSScriptRoot "jarvis.py"), "--workspace", $Workspace,
    "--root", $Root, "--allow-commands", "--allow-web")
if ($Text) { $arguments += "--text" }
if ($McpConfig) { $arguments += @("--mcp-config", $McpConfig) }
& python @arguments
exit $LASTEXITCODE

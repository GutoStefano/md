# Registers the BatisAnalyser connector (MCP server) in the Claude Desktop app.
# Merges into claude_desktop_config.json without touching other settings.
$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent $PSScriptRoot
$PyExe   = Join-Path $env:LOCALAPPDATA "BatisAnalyser\runtime\python\python.exe"
$Server  = Join-Path $AppRoot "mcp_server.py"

Write-Host "=== BatisAnalyser - conector do Claude Desktop ===" -ForegroundColor Cyan

if (-not (Test-Path $PyExe)) {
    Write-Host "Runtime nao encontrado. Rode install.bat primeiro." -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $Server)) {
    Write-Host "mcp_server.py nao encontrado em $AppRoot" -ForegroundColor Red
    exit 1
}

$cfgDir  = Join-Path $env:APPDATA "Claude"
$cfgPath = Join-Path $cfgDir "claude_desktop_config.json"
if (-not (Test-Path $cfgDir)) { New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null }

if (Test-Path $cfgPath) {
    Copy-Item $cfgPath "$cfgPath.bak" -Force
    Write-Host "Backup: $cfgPath.bak"
    $json = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
} else {
    $json = [pscustomobject]@{}
}

if (-not ($json.PSObject.Properties.Name -contains 'mcpServers') -or $null -eq $json.mcpServers) {
    $json | Add-Member -NotePropertyName mcpServers -NotePropertyValue ([pscustomobject]@{}) -Force
}

$entry = [pscustomobject]@{ command = $PyExe; args = @($Server) }
Add-Member -InputObject $json.mcpServers -NotePropertyName batisanalyser -NotePropertyValue $entry -Force

$out = $json | ConvertTo-Json -Depth 30
[System.IO.File]::WriteAllText($cfgPath, $out, (New-Object System.Text.UTF8Encoding($false)))

Write-Host ""
Write-Host "Conector 'batisanalyser' instalado em:" -ForegroundColor Green
Write-Host "  $cfgPath"
Write-Host ""
Write-Host "IMPORTANTE: feche e reabra o app do Claude (Desktop) para ativar." -ForegroundColor Yellow

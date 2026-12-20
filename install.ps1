<#
.SYNOPSIS
  Installs "UpDive — AI Desktop Control for Antigravity IDE" on Windows.
.DESCRIPTION
  1. Creates a local Python virtual environment (.venv) and installs requirements.txt.
  2. Installs the Antigravity plugin bundle into %USERPROFILE%\.gemini\config\plugins\updive-desktop
     with mcp_config.json automatically configured to this repository's local paths.
#>

$ErrorActionPreference = "Stop"

$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $RepoDir ".venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"
$PipExe = Join-Path $VenvDir "Scripts\pip.exe"
$ServerPy = Join-Path $RepoDir "server.py"

Write-Host "=== UpDive — AI Desktop Control for Antigravity IDE Installer ===" -ForegroundColor Cyan

if (-not (Test-Path $PythonExe)) {
    Write-Host "[1/3] Creating Python virtual environment (.venv)..." -ForegroundColor Yellow
    python -m venv $VenvDir
} else {
    Write-Host "[1/3] Python virtual environment already exists." -ForegroundColor Green
}

Write-Host "[2/3] Installing Python dependencies..." -ForegroundColor Yellow
& $PipExe install --upgrade pip | Out-Null
& $PipExe install -r (Join-Path $RepoDir "requirements.txt")

Write-Host "[3/3] Installing Antigravity plugin bundle..." -ForegroundColor Yellow
$PluginSrc = Join-Path $RepoDir "plugin\updive-desktop"
$PluginDst = Join-Path $env:USERPROFILE ".gemini\config\plugins\updive-desktop"

New-Item -ItemType Directory -Force -Path $PluginDst | Out-Null
Copy-Item -Path (Join-Path $PluginSrc "*") -Destination $PluginDst -Recurse -Force

$McpConfig = @{
    mcpServers = @{
        "updive-desktop" = @{
            command = $PythonExe
            args    = @($ServerPy)
        }
    }
} | ConvertTo-Json -Depth 4

Set-Content -Path (Join-Path $PluginDst "mcp_config.json") -Value $McpConfig -Encoding UTF8

Write-Host ""
Write-Host "Installation complete!" -ForegroundColor Green
Write-Host "Plugin installed to: $PluginDst"
Write-Host "Restart Antigravity IDE once, then type /updive-desktop or ask Antigravity to control any Windows app."

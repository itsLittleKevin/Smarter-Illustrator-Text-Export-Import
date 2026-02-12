# translate.ps1 — One-step translate: sets up venv if needed, then runs translation.
#
# Prerequisites: Python 3.8+ on PATH, and an OpenAI-compatible server running
#                (e.g. LM Studio at http://localhost:1234)
#
# Usage:
#   .\translate.ps1                        # translate files in ./Ai-Files
#   .\translate.ps1 -Folder .\MyDesigns    # translate files in a custom folder
#   .\translate.ps1 -DryRun               # preview segments without translating
#   .\translate.ps1 -Manual               # produce template for manual translation

param(
    [string]$Folder = $null,
    [switch]$DryRun,
    [switch]$Manual
)

$ErrorActionPreference = "Stop"
$VenvDir = Join-Path $PSScriptRoot "venv"
$Py      = Join-Path $VenvDir "Scripts\python.exe"

# — Setup venv + install requests if needed —
if (-not (Test-Path $Py)) {
    Write-Output "Creating virtual environment..."
    python -m venv $VenvDir
    & $Py -m pip install --upgrade pip --quiet
    & $Py -m pip install requests --quiet
    Write-Output "Setup complete."
} else {
    # Make sure requests is installed
    & $Py -c "import requests" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Output "Installing requests..."
        & $Py -m pip install requests --quiet
    }
}

# — Build arguments —
if (-not $Folder) { $Folder = Join-Path $PSScriptRoot "Ai-Files\original" }

$pyArgs = @((Join-Path $PSScriptRoot "smart_translate.py"), $Folder)
if ($Manual)  { $pyArgs += "--mode"; $pyArgs += "manual" }
else          { $pyArgs += "--mode"; $pyArgs += "api" }
if ($DryRun)  { $pyArgs += "--dry-run" }

& $Py @pyArgs

$ErrorActionPreference = 'Stop'
$weeklyPython = Join-Path (Split-Path $PSScriptRoot -Parent) '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $weeklyPython)) { throw 'Run scripts\setup.ps1 first.' }
& $weeklyPython -B (Join-Path $PSScriptRoot 'weekly.py') @args
exit $LASTEXITCODE

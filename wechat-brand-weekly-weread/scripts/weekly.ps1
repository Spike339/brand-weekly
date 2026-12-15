param([Parameter(ValueFromRemainingArguments=$true)][string[]]$WeeklyArguments)
$ErrorActionPreference = 'Stop'
$weeklyRoot = Split-Path $PSScriptRoot -Parent
$weeklyPython = Join-Path $weeklyRoot '.venv/Scripts/python.exe'
$weeklyEntry = Join-Path $PSScriptRoot 'weekly.py'
if (Test-Path $weeklyPython) {
    & $weeklyPython $weeklyEntry @WeeklyArguments
} elseif (Get-Command uv -ErrorAction SilentlyContinue) {
    & uv run $weeklyEntry @WeeklyArguments
} else { throw 'Run scripts/setup.ps1 with Python 3.11+ first, or install uv.' }
exit $LASTEXITCODE

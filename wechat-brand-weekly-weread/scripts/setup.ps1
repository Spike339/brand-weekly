$ErrorActionPreference = 'Stop'
$weeklyRoot = Split-Path $PSScriptRoot -Parent
$weeklyEnv = Join-Path $weeklyRoot '.venv'
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -m venv $weeklyEnv
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python -m venv $weeklyEnv
} else { throw 'Python 3.11+ is required.' }
if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated Python environment.' }
& (Join-Path $weeklyEnv 'Scripts/python.exe') -m pip install --disable-pip-version-check -r (Join-Path $weeklyRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
Write-Output 'Dependencies prepared. No browser or collection was started.'

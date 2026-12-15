$ErrorActionPreference = 'Stop'
$weeklyRoot = Split-Path $PSScriptRoot -Parent
$weeklyEnv = Join-Path $weeklyRoot '.venv'
$weeklyPrefix = @()
if ($env:PYTHON) {
    $weeklySystemPython = $env:PYTHON
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $weeklySystemPython = 'py'
    $weeklyPrefix = @('-3')
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $weeklySystemPython = 'python'
} else { throw 'Python 3.11+ is required.' }
& $weeklySystemPython @weeklyPrefix -c 'import sys; sys.exit(sys.version_info < (3,11))'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ required. Set PYTHON to its executable path.' }
& $weeklySystemPython @weeklyPrefix -m venv $weeklyEnv
if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated Python environment.' }
$weeklyPython = Join-Path $weeklyEnv 'Scripts/python.exe'
& $weeklyPython -m pip install --disable-pip-version-check -r (Join-Path $weeklyRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $weeklyPython -B (Join-Path $PSScriptRoot 'weekly.py') --version
if ($LASTEXITCODE -ne 0) { throw 'Cannot load the installed skill.' }
Write-Output 'Dependencies prepared. No browser or collection was started.'

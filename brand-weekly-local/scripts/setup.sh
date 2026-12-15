#!/bin/sh
set -eu
weekly_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
weekly_python=${PYTHON:-}
if [ -z "$weekly_python" ]; then
  for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3,11))'; then
      weekly_python=$candidate
      break
    fi
  done
fi
if [ -z "$weekly_python" ] || ! "$weekly_python" -c 'import sys; sys.exit(sys.version_info < (3,11))'; then
  printf '%s\n' 'Python 3.11+ required. Set PYTHON to its executable path.' >&2
  exit 2
fi
"$weekly_python" -m venv "$weekly_root/.venv"
"$weekly_root/.venv/bin/python" -m pip install --disable-pip-version-check -r "$weekly_root/requirements.txt"
"$weekly_root/.venv/bin/python" -B "$weekly_root/scripts/weekly.py" --version
printf '%s\n' 'Dependencies prepared. No browser or collection was started.'

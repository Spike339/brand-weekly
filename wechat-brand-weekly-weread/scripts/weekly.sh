#!/bin/sh
set -eu
weekly_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ -x "$weekly_root/.venv/bin/python" ]; then
  exec "$weekly_root/.venv/bin/python" "$weekly_root/scripts/weekly.py" "$@"
elif command -v uv >/dev/null 2>&1; then
  exec uv run "$weekly_root/scripts/weekly.py" "$@"
else
  printf '%s\n' 'Run scripts/setup.sh with Python 3.11+ first, or install uv.' >&2
  exit 2
fi

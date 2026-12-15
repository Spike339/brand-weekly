#!/bin/sh
set -eu
weekly_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ ! -x "$weekly_root/.venv/bin/python" ]; then
  printf '%s\n' 'Run sh scripts/setup.sh first.' >&2
  exit 2
fi
exec "$weekly_root/.venv/bin/python" -B "$weekly_root/scripts/weekly.py" "$@"

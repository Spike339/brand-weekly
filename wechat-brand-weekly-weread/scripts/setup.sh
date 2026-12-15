#!/bin/sh
set -eu
weekly_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
weekly_python=${PYTHON:-python3}
"$weekly_python" -m venv "$weekly_root/.venv"
"$weekly_root/.venv/bin/python" -m pip install --disable-pip-version-check -r "$weekly_root/requirements.txt"
printf '%s\n' 'Dependencies prepared. No browser or collection was started.'

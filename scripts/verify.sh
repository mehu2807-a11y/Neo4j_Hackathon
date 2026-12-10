#!/usr/bin/env bash
set -euo pipefail
PYTHON_BIN="${PYTHON:-.venv/bin/python}"
if [ ! -x "$PYTHON_BIN" ] && [ -x ".venv/Scripts/python.exe" ]; then
  PYTHON_BIN=".venv/Scripts/python.exe"
elif [ ! -x "$PYTHON_BIN" ]; then
  PYTHON_BIN="python"
fi
exec "$PYTHON_BIN" scripts/verify.py "$@"

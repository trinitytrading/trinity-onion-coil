#!/usr/bin/env bash
# Starts the Neutral panel on http://127.0.0.1:8766 (local only). Add --demo for sample data.
cd "$(dirname "$0")" || exit 1
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" neutral.py --panel "$@"

#!/usr/bin/env bash
# Starts the Trinity Control Panel (127.0.0.1 only). Ctrl+C stops it. Add --demo for sample data.
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x ./.venv/bin/python ] && PY=./.venv/bin/python
exec "$PY" tcp/tcp_server.py "$@"

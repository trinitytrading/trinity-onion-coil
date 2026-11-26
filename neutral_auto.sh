#!/usr/bin/env bash
# cron wrapper for auto-store (*/5 * * * *). Does nothing unless neutral.auto_store is true AND live trading is on in config.json.
cd "$(dirname "$0")" || exit 1
mkdir -p logs
./.venv/bin/python neutral.py --auto >> logs/neutral-auto.log 2>&1

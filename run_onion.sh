#!/usr/bin/env bash
# cron wrapper (every 5 min: */5 * * * * /full/path/run_onion.sh). Trades live ONLY if config.json says "live": true (--set-live on); otherwise a dry-run.
cd "$(dirname "$0")" || exit 1
mkdir -p logs
./.venv/bin/python onion_runner.py --live >> logs/scheduler.log 2>&1

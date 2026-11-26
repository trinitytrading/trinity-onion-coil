@echo off
REM Task Scheduler wrapper. It trades live ONLY if config.json says "live": true (control panel switch or --set-live on). Otherwise it is a dry-run.
cd /d "%~dp0"
if not exist logs mkdir logs
".venv\Scripts\python.exe" onion_runner.py --live >> logs\scheduler.log 2>&1

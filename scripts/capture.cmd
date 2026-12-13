@echo off
rem Scheduled capture for Windows Task Scheduler (see docs/capture_from_india.md).
cd /d "%~dp0.."
if not exist data mkdir data
python scripts\capture_push.py >> data\capture.log 2>&1

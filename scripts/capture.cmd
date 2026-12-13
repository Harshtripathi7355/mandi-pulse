@echo off
rem Scheduled capture for Windows Task Scheduler (see docs/capture_from_india.md).
cd /d "%~dp0.."
if not exist data mkdir data
set PY=python
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
rem Output goes to a file: without this, Python uses the ANSI code page and non-ASCII text fails.
set PYTHONIOENCODING=utf-8
echo ==== %DATE% %TIME% >> data\capture.log
%PY% scripts\capture_push.py >> data\capture.log 2>&1

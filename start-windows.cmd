@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  python run.py --open
) else (
  py -3 run.py --open
)
if errorlevel 1 (
  echo Please check the error above. This demo needs Python 3.10 or later.
  pause
)

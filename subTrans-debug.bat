@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo subTrans (console mode) - logs and crashes stay visible in this window
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run: python -m venv .venv ^&^& .venv\Scripts\python -m pip install -r requirements.txt
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "app.py"
pause

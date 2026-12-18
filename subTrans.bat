@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo starting subTrans ...
echo   - keep the game window in the foreground
echo   - click 开始识别 in the app, then switch to the game
if not exist ".venv\Scripts\pythonw.exe" (
  echo [ERROR] .venv not found. Run: python -m venv .venv ^&^& .venv\Scripts\python -m pip install -r requirements.txt
  pause
  exit /b 1
)
start "subTrans" ".venv\Scripts\pythonw.exe" "app.py"
exit /b 0

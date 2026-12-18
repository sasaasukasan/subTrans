@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === subTrans 打包（PyInstaller, onedir） ===
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] 找不到 .venv，先在项目根目录执行：
  echo   python -m venv .venv ^&^& .venv\Scripts\python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple/
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install -q pyinstaller -i https://pypi.tuna.tsinghua.edu.cn/simple/
if errorlevel 1 (
  echo [ERROR] pyinstaller 安装失败，检查网络或换镜像
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m PyInstaller subTrans.spec --noconfirm
if errorlevel 1 (
  echo [ERROR] 打包失败，看上面的报错
  pause
  exit /b 1
)
echo.
echo 打包完成： dist\subTrans\subTrans.exe
echo   - 整个 dist\subTrans 文件夹一起拷走就能用（绿色版）
echo   - 首次运行会在 exe 旁边生成 config\config.json
echo   - 自检： dist\subTrans\subTrans.exe --check   然后看 selfcheck.log
pause

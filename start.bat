@echo off
REM Windows 启动脚本：工作目录与 Python 选择对齐 start.sh（无 caffeinate）。
REM 监听端口在 Web「定时任务」保存；需要热更新时传入 --reload，例如 start.bat --reload
setlocal
cd /d "%~dp0"

if defined PYTHON (
  set "_PY=%PYTHON%"
) else if exist ".venv\Scripts\python.exe" (
  set "_PY=.venv\Scripts\python.exe"
) else (
  set "_PY=python"
)

echo [x-agent] "%_PY%" app.py %*
"%_PY%" app.py %*
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
  echo [x-agent] 退出码 %EXITCODE%
  pause
)
endlocal & exit /b %EXITCODE%

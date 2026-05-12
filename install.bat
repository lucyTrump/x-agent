@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
echo [x-agent] 工作目录: %CD%

set "_REQ=requirements-windows.txt"

REM 优先使用已存在的虚拟环境里的 Python
if exist ".venv\Scripts\python.exe" (
  set "_PY=.venv\Scripts\python.exe"
  goto have_python
)

REM 创建 venv：优先 Python Launcher 的 -3，再退回 python
where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 (
    echo [x-agent] 使用 py -3 创建虚拟环境...
    py -3 -m venv .venv
    if errorlevel 1 goto py_fail
    set "_PY=.venv\Scripts\python.exe"
    goto have_python
  )
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
  python -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 (
    echo [x-agent] 使用 python 创建虚拟环境...
    python -m venv .venv
    if errorlevel 1 goto py_fail
    set "_PY=.venv\Scripts\python.exe"
    goto have_python
  )
)

echo [x-agent] 错误：未找到可用的 Python 3.10+。请从 https://www.python.org/downloads/ 安装，并勾选「Add Python to PATH」。
exit /b 1

:py_fail
echo [x-agent] 错误：创建虚拟环境失败。
exit /b 1

:have_python
echo [x-agent] 使用解释器: "%_PY%"
"%_PY%" -c "import sys; print(sys.version)" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
  echo [x-agent] 内部错误：未找到 .venv\Scripts\python.exe
  exit /b 1
)

echo [x-agent] 升级 pip...
"%_PY%" -m pip install --upgrade pip
if errorlevel 1 exit /b 1

echo [x-agent] 安装依赖（%_REQ%，不含 macOS 专用 PyObjC）...
"%_PY%" -m pip install -r "%_REQ%"
if errorlevel 1 exit /b 1

echo [x-agent] 安装完成。启动服务请双击 start.bat，或在当前目录执行 start.bat
endlocal & exit /b 0

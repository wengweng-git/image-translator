@echo off
setlocal
cd /d "%~dp0"

set "VENV_PY=%~dp0.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [Image Translator] Creating virtual environment and installing dependencies...
    python -m venv .venv
    if errorlevel 1 (
        echo [Error] Failed to create venv. Please install Python 3.9+.
        pause
        exit /b 1
    )
    set NO_PROXY=*
    "%VENV_PY%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
    if errorlevel 1 (
        echo [Error] Failed to install dependencies.
        pause
        exit /b 1
    )
)

"%VENV_PY%" -c "import socket, sys; s = socket.socket(); s.settimeout(0.5); r = s.connect_ex(('127.0.0.1', 8765)); s.close(); sys.exit(0 if r == 0 else 1)"
if not errorlevel 1 (
    echo [图译] 服务已在运行，正在打开浏览器 http://127.0.0.1:8765 ...
    start "" "http://127.0.0.1:8765"
    ping -n 2 127.0.0.1 >nul
    exit /b 0
)

echo ==============================================
echo   图译 (Image Translator) 正在启动...
echo   浏览器将自动打开 http://127.0.0.1:8765
echo   关闭此窗口即可停止服务
echo ==============================================
echo.

"%VENV_PY%" app.py --host 127.0.0.1 --port 8765
pause
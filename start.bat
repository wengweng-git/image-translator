@echo off
setlocal
cd /d "%~dp0"

set "PORT=18765"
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

"%VENV_PY%" -c "import json, sys, urllib.request; req=urllib.request.urlopen('http://127.0.0.1:%PORT%/api/health', timeout=0.8); data=json.loads(req.read().decode()); sys.exit(0 if data.get('app')=='image-translator' else 1)" 2>nul
if not errorlevel 1 (
    echo [图译] 服务已在运行，正在打开浏览器 http://127.0.0.1:%PORT% ...
    start "" "http://127.0.0.1:%PORT%"
    ping -n 2 127.0.0.1 >nul
    exit /b 0
)

echo ==============================================
echo   图译 (Image Translator) 正在启动...
echo   浏览器将自动打开 http://127.0.0.1:%PORT%
echo   关闭此窗口即可停止服务
echo ==============================================
echo.

"%VENV_PY%" app.py --host 127.0.0.1 --port %PORT%
pause
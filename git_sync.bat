@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%"
for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Git.MinGit_*") do set "PATH=%%D\cmd;!PATH!"
for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\GitHub.cli_*") do set "PATH=%%D\bin;!PATH!"

where git >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 git 命令，请先安装 Git。
    pause
    exit /b 1
)

for /f "tokens=3" %%A in ('reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings" /v ProxyEnable 2^>nul') do set "PX_EN=%%A"
if /i "!PX_EN!"=="0x1" (
    for /f "tokens=3" %%B in ('reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings" /v ProxyServer 2^>nul') do set "PX_SRV=%%B"
    if not "!PX_SRV!"=="" (
        set "HTTP_PROXY=http://!PX_SRV!"
        set "HTTPS_PROXY=http://!PX_SRV!"
        echo [Git同步] 已自动启用系统代理：!HTTPS_PROXY!
    )
)

echo ==============================================
echo   当前变更文件列表 (git status)
echo ==============================================
git status --short
echo.

git status --porcelain | findstr . >nul
if errorlevel 1 (
    echo [提示] 当前没有需要提交的修改。
    pause
    exit /b 0
)

set /p "MSG=请输入本次提交说明（直接回车使用默认说明）: "
if "!MSG!"=="" set "MSG=chore: update project files"

git add -A
git commit -m "!MSG!"
if errorlevel 1 (
    echo [错误] 提交失败，请检查上方信息。
    pause
    exit /b 1
)

echo.
echo [Git同步] 正在推送到 origin main...
git push origin main
if errorlevel 1 (
    echo [错误] 推送失败，请检查网络或代理设置。
    pause
    exit /b 1
)

echo.
echo [成功] 已完成本地提交并同步到 GitHub！
pause
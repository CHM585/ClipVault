@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   ClipVault - 全网视频极速保存工坊 (一键安装启动)
echo ================================================

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.10+ (https://www.python.org/downloads/)
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] 正在创建独立虚拟环境 .venv ...
    python -m venv .venv
)

echo [2/3] 正在检查并安装依赖包 (首次约需 1 分钟)...
".venv\Scripts\pip.exe" install -q -r requirements.txt

echo [3/3] 正在启动服务 http://127.0.0.1:8765 ...
start "" http://127.0.0.1:8765
".venv\Scripts\python.exe" -m uvicorn server:app --host 127.0.0.1 --port 8765
pause

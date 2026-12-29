@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================
echo   ClipVault - 全网视频极速保存工坊
echo ==========================================
echo 正在启动本地服务 http://127.0.0.1:8765 ...
start "" http://127.0.0.1:8765
"%~dp0.venv\Scripts\python.exe" -m uvicorn server:app --host 127.0.0.1 --port 8765
pause

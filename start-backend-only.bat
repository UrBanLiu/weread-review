@echo off
REM 微信读书复盘工具 - 一键启动
REM 双击本文件即可启动后端服务，然后浏览器打开 http://localhost:8000
cd /d "%~dp0backend"
set PYTHONPATH=.
"C:\Users\15623\.workbuddy\binaries\python\envs\default\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause

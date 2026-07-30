@echo off
REM 微信读书复盘工具 - 一键启动
REM 双击本文件即可启动后端服务。
REM 本机浏览器打开 http://localhost:8000 ；同 WiFi 下手机打开 http://<本机局域网IP>:8000 （IP 用 ipconfig 查 IPv4）
REM 注意：host 为 0.0.0.0 时，同一局域网内的设备都能访问本工具（无登录鉴权，请仅在可信 WiFi 下使用）。
cd /d "%~dp0backend"
set PYTHONPATH=.
"C:\Users\15623\.workbuddy\binaries\python\envs\default\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause

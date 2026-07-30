@echo off
REM 启动本机私有 CookieCloud 服务（端口 8088）
REM 保持此窗口开着，服务即运行；关闭窗口即停止。
REM 浏览器插件的「服务器」字段须填 http://localhost:8088 才能同步到本机。
cd /d "%~dp0cookiecloud-server\api"
node app.js
pause

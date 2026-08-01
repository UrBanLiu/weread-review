@echo off
REM 微信读书复盘工具 - 开机自启：登录后自动拉起 后端(8000) + 私有 CookieCloud 服务(8088)
REM 本文件放在「启动」文件夹，以最小化后台窗口运行，无需手动操作。
REM 关闭对应窗口会停止该服务；如需停止请用任务管理器结束 uvicorn / node 进程。
REM 日志：cc-startup.log（CookieCloud）、backend-startup.log（后端）

SET PROJ=D:\workbudy\work-budd-NOTE\weread-review
SET PY=C:\Users\15623\.workbuddy\binaries\python\envs\default\Scripts\python.exe
SET NODE=C:\Users\15623\.workbuddy\binaries\node\versions\22.22.2\node.exe

REM 1) 私有 CookieCloud 服务 (8088)
if exist "%PROJ%\cookiecloud-server\api\app.js" (
  start "CookieCloud-8088" /min cmd /c "echo [%date% %time%] launching CookieCloud >> %PROJ%\cc-startup.log 2>&1 & cd /d %PROJ%\cookiecloud-server\api && %NODE% app.js >> %PROJ%\cc-startup.log 2>&1"
)

REM 2) 后端 (8000)
if exist "%PROJ%\backend\app\main.py" (
  start "WeReadBackend-8000" /min cmd /c "echo [%date% %time%] launching backend >> %PROJ%\backend-startup.log 2>&1 & cd /d %PROJ%\backend && set PYTHONPATH=. && %PY% -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >> %PROJ%\backend-startup.log 2>&1"
)

exit

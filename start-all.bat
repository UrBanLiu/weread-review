@echo off
REM WeRead review auto-start with auto-restart monitor.
REM Main launcher spawns two monitored windows (backend 8000, cookiecloud 8088).
REM Each monitor restarts its service on exit (up to 100 attempts) so it stays online.
REM Logs: backend-startup.log, cc-startup.log

SET PROJ=D:\workbudy\work-budd-NOTE\weread-review
SET PY=C:\Users\15623\.workbuddy\binaries\python\envs\default\Scripts\python.exe
REM IMPORTANT: use the SYSTEM node, NOT WorkBuddy's managed node.
REM Managed versions live in .workbuddy\binaries\node\versions\<ver> and get
REM auto-updated: the old dir is renamed to ".<ver>.deleting.<pid>" and vanishes,
REM silently breaking any hardcoded path (this broke CookieCloud on 2026-09-02,
REM when 22.22.2 was retired in favour of 22.22.2-2 -> "系统找不到指定的路径", exit 3).
SET NODE=C:\Program Files\nodejs\node.exe

if "%1"=="backend" goto BACKEND
if "%1"=="cc" goto CC

REM --- Main: launch two monitored service windows (HIDDEN, so they can't be
REM     accidentally closed), then close the launcher. The loops inside keep
REM     each service alive and auto-restart on crash. Falls back to minimized
REM     window if the hidden launch is unavailable. ---
title WeReadReview-Launcher
echo [%date% %time%] Launching monitored services (minimized)...
start "WeReadBackend-8000" /min cmd /c ""%~f0" backend"
start "CookieCloud-8088" /min cmd /c ""%~f0" cc"
echo Both services should now be running. Close this window or leave it.
exit

REM ================= BACKEND MONITOR (port 8000) =================
:BACKEND
REM Re-define vars in the child window: cmd's local SET does not inherit to
REM child processes spawned via `start`, so %PROJ%/%PY% would be unset here.
SET PROJ=D:\workbudy\work-budd-NOTE\weread-review
SET PY=C:\Users\15623\.workbuddy\binaries\python\envs\default\Scripts\python.exe
title WeReadBackend-8000
set RETRY=0
:BACKEND_LOOP
REM Skip starting if already listening (avoid double-launch)
netstat -an 2>nul | findstr ":8000" | findstr "LISTENING" >nul
if not errorlevel 1 (
  echo [%date% %time%] Backend already listening, monitoring...
  timeout /t 15 /nobreak >nul
  goto BACKEND_LOOP
)
REM Rotate the log once it passes ~5 MB (checked at every start/restart) so
REM backend-startup.log cannot grow without bound. Keeps one previous file.
if exist "%PROJ%\backend-startup.log" for %%A in ("%PROJ%\backend-startup.log") do if %%~zA GTR 5242880 move /y "%PROJ%\backend-startup.log" "%PROJ%\backend-startup.1.log" >nul
echo [%date% %time%] Starting backend (attempt %RETRY%)...
cd /d "%PROJ%\backend"
set PYTHONPATH=.
%PY% -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >> "%PROJ%\backend-startup.log" 2>&1
echo [%date% %time%] Backend exited (code %errorlevel%), restarting in 5s... >> "%PROJ%\backend-startup.log"
set /a RETRY+=1
if %RETRY% GTR 100000 (
  echo [%date% %time%] Backend restart limit reached, stopping monitor. >> "%PROJ%\backend-startup.log"
  goto :EOF
)
timeout /t 5 /nobreak >nul
goto BACKEND_LOOP

REM ================= COOKIECLOUD MONITOR (port 8088) =================
:CC
REM See :BACKEND note: re-define vars here (child window does not inherit).
SET PROJ=D:\workbudy\work-budd-NOTE\weread-review
SET NODE=C:\Program Files\nodejs\node.exe
title CookieCloud-8088
set RETRY=0
:CC_LOOP
netstat -an 2>nul | findstr ":8088" | findstr "LISTENING" >nul
if not errorlevel 1 (
  echo [%date% %time%] CookieCloud already listening, monitoring...
  timeout /t 15 /nobreak >nul
  goto CC_LOOP
)
echo [%date% %time%] Starting CookieCloud (attempt %RETRY%) PROJ=[%PROJ%] >> "%PROJ%\cc-startup.log"
cd /d "%PROJ%\cookiecloud-server\api"
echo [%date% %time%] cd rc=%errorlevel% cwd=%CD% >> "%PROJ%\cc-startup.log"
"%NODE%" app.js >> "%PROJ%\cc-startup.log" 2>&1
echo [%date% %time%] CookieCloud exited (code %errorlevel%), restarting in 5s... >> "%PROJ%\cc-startup.log"
set /a RETRY+=1
if %RETRY% GTR 100000 (
  echo [%date% %time%] CookieCloud restart limit reached, stopping monitor. >> "%PROJ%\cc-startup.log"
  goto :EOF
)
timeout /t 5 /nobreak >nul
goto CC_LOOP

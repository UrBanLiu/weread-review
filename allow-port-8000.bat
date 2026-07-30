@echo off
chcp 65001 >nul 2>&1
cls
echo ============================================
echo  WeReadReview - Allow port 8000 (phone access)
echo ============================================
echo.

net session >nul 2>&1
if %errorlevel%==0 (
  echo  [OK] Running as Administrator.
) else (
  echo  [ERROR] NOT running as Administrator!
  echo  Right-click this .bat, choose "Run as administrator".
  echo  Then retry.
  echo.
  pause
  exit /b 1
)

echo  Adding Windows Firewall rule for port 8000 ...
netsh advfirewall firewall delete rule name="WeReadReview HTTP 8000" >nul 2>&1
netsh advfirewall firewall add rule name="WeReadReview HTTP 8000" dir=in action=allow protocol=TCP localport=8000

echo.
if %errorlevel%==0 (
  echo  [SUCCESS] Port 8000 is now allowed.
  echo  On your PHONE (same WiFi), open:
  echo    http://192.168.3.31:8000
  echo  To verify on this PC, run in cmd:
  echo    curl http://192.168.3.31:8000/health
  echo  (If PC IP changed, use 'ipconfig' to check IPv4)
) else (
  echo  [FAILED] Could not add rule. Re-run as Administrator.
)
echo.
pause

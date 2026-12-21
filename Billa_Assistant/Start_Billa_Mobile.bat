@echo off
title Billa Smart Home - Mobile Wi-Fi Mode (HTTPS)
cd /d "%~dp0"
set BILLA_HOST=0.0.0.0
set BILLA_PORT=5055
set BILLA_SSL=1

echo ========================================================
echo   Billa Smart Home - Mobile Wi-Fi Mode (HTTPS)
echo ========================================================
echo Checking Windows Firewall rule for port 5055...
netsh advfirewall firewall show rule name="Billa Assistant 5055" >nul 2>&1
if errorlevel 1 (
  netsh advfirewall firewall add rule name="Billa Assistant 5055" dir=in action=allow protocol=TCP localport=5055 >nul 2>&1
)
echo.
echo Open the "Billa HTTPS Mobile" URL shown below in Phone Chrome!
echo First time tap: Advanced -^> Proceed (allows Phone Mic).
echo First time on /login: Create Account with Mobile Number, then Login!
echo ========================================================
python app.py
pause

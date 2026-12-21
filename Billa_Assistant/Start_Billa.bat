@echo off
title Billa Smart Home Voice Assistant
cd /d "%~dp0"
set BILLA_HOST=0.0.0.0
set BILLA_PORT=5055
set BILLA_SSL=1
echo Starting Billa Smart Home (HTTPS + Mobile Wi-Fi enabled)...
start "" https://127.0.0.1:5055
python app.py
pause

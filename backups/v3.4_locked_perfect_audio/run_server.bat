@echo off
title Mehfil Voice Studio Server
echo ===================================================
echo 🌙 Starting Mehfil Voice Studio on http://127.0.0.1:8000
echo ===================================================
cd /d "%~dp0"
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
pause

@echo off
title Mehfil Voice Studio Server
echo ===================================================
echo 🌙 Starting Mehfil Voice Studio on http://127.0.0.1:8000
echo ===================================================
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    .venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
) else (
    python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
)
pause

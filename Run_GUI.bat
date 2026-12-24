@echo off
title HyperOS Debloater & Battery Manager
cd /d "%~dp0"
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw main.py
) else (
    python main.py
)

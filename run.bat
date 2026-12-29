@echo off
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 mangatool.py %*
) else (
    python mangatool.py %*
)
if errorlevel 1 pause

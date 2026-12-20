@echo off
title Smart Lab - Configure Automatic Startup
color 0a

echo =========================================================
echo    SMART LAB WORKSTATION - CONFIGURE AUTOSTART (LOGON)
echo =========================================================
echo.

cd /d "%~dp0"

py --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    set PY_CMD=python
) else (
    set PY_CMD=py
)

%PY_CMD% setup_autostart_task.py --install

echo.
pause


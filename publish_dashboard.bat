@echo off
title Publish Smart Lab Teacher Dashboard
color 0a

echo =========================================================
echo       PUBLISHING SMART LAB TEACHER DASHBOARD ONLINE
echo =========================================================
echo.

py --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    set PY_CMD=python
) else (
    set PY_CMD=py
)

%PY_CMD% publish.py

pause

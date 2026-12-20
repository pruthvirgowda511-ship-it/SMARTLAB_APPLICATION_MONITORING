@echo off
title Smart Lab Workstation Agent
color 0b

echo =========================================================
echo       SMART LAB APPLICATION MONITORING - WORKSTATION
echo =========================================================
echo.

cd /d "%~dp0"

echo Checking Python installation...
py --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    python --version >nul 2>&1
    if %ERRORLEVEL% NEQ 0 (
        echo [ERROR] Python is not installed or not in PATH!
        echo Please install Python 3 on this computer from python.org
        pause
        exit /b 1
    )
    set PY_CMD=python
) else (
    set PY_CMD=py
)

echo Installing / verifying required libraries (requests, psutil)...
%PY_CMD% -m pip install requests psutil --quiet

set CONFIG_FILE=%~dp0workstation_config.json
set HAS_VALID_CONFIG=0

if exist "%CONFIG_FILE%" (
    %PY_CMD% -c "import json, sys; cfg = json.load(open(r'%CONFIG_FILE%', 'r', encoding='utf-8')); sys.exit(0 if cfg.get('pc_number') and cfg.get('lab_room') else 1)" >nul 2>&1
    if not errorlevel 1 (
        set HAS_VALID_CONFIG=1
    )
)

if %HAS_VALID_CONFIG% EQU 1 (
    echo [INFO] Existing workstation configuration detected in workstation_config.json.
    echo Launching Smart Lab Workstation Agent automatically...
    goto run_loop
)

echo.
echo [FIRST-TIME SETUP] Configure this computer's workstation identity:
set /p PC_NUM="Enter PC Number (e.g. PC-01): "
set /p LAB_RM="Enter Lab Room (e.g. LAB-1): "

if "%PC_NUM%"=="" set PC_NUM=PC-01
if "%LAB_RM%"=="" set LAB_RM=LAB-1

:run_loop
echo.
echo Launching Smart Lab Workstation Agent...
if %HAS_VALID_CONFIG% EQU 1 (
    %PY_CMD% student_standalone_agent.py
) else (
    %PY_CMD% student_standalone_agent.py --server http://10.193.5.54:5000 --pc "%PC_NUM%" --room "%LAB_RM%"
    rem Once first launch completes, subsequent loops have valid config
    set HAS_VALID_CONFIG=1
)

set EXIT_CODE=%ERRORLEVEL%
if %EXIT_CODE% NEQ 0 (
    echo.
    echo [CRASH RECOVERY] Student Agent terminated unexpectedly (Exit Code: %EXIT_CODE%).
    echo Restarting automatically in 5 seconds... (Press Ctrl+C to stop)
    timeout /t 5 /nobreak >nul
    goto run_loop
)

echo.
echo Smart Lab Workstation Agent closed.
pause

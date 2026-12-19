@echo off
title Reddit Automation
setlocal enabledelayedexpansion

echo ====================================
echo  Reddit Multi Project Automation
echo ====================================

REM 1. Validation
if not exist "venv" goto NO_VENV
if not exist "main.py" goto NO_MAIN
if not exist "config.py" goto NO_CONFIG
if not exist "requirements.txt" goto NO_REQ
goto CHECK_VENV_VALIDITY

:NO_VENV
echo Error: Virtual environment (venv) not found.
echo Please run install.bat first to set up the environment.
pause
exit /b 1

:NO_MAIN
echo Error: main.py is missing!
echo Please run install.bat to check the installation structure.
pause
exit /b 1

:NO_CONFIG
echo Error: config.py is missing!
echo Please run install.bat to check the installation structure.
pause
exit /b 1

:NO_REQ
echo Error: requirements.txt is missing!
echo Please run install.bat to check the installation structure.
pause
exit /b 1

:CHECK_VENV_VALIDITY
if not exist "venv\Scripts\python.exe" (
    echo Error: Virtual environment python executable not found: venv\Scripts\python.exe
    echo Please run install.bat to recreate the virtual environment.
    pause
    exit /b 1
)

venv\Scripts\python.exe -c "import sys" >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo Error: Virtual environment is broken or invalid.
    echo Please run install.bat to recreate the virtual environment.
    pause
    exit /b 1
)

goto START_APP

:START_APP
REM Create logs directory if missing
if not exist "logs" mkdir "logs"

REM 2. Optional Internet Check
ping -n 1 google.com >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [WARNING] Internet connection seems offline. Online operations may fail.
    echo [%DATE% %TIME%] Warning: Launching without active internet connection >> logs\startup.log
)

REM 3. Log startup
echo [%DATE% %TIME%] Application startup initiated >> logs\startup.log
for /f "tokens=2" %%v in ('venv\Scripts\python.exe -V') do set PY_VER=%%v
echo [%DATE% %TIME%] Python Version: !PY_VER! >> logs\startup.log

REM 4. Activate Environment
call venv\Scripts\activate.bat
if %ERRORLEVEL% neq 0 (
    echo Error: Failed to activate virtual environment.
    echo [%DATE% %TIME%] Error: venv activation failed >> logs\startup.log
    pause
    exit /b 1
)

REM 5. User Interface confirmation
echo  [Yes] Environment Ready
echo  [Yes] Configuration Verified
echo  [Yes] Launching...
echo ====================================
echo [%DATE% %TIME%] Launching main.py... >> logs\startup.log

REM 6. Launch Application
venv\Scripts\python.exe main.py
set EXIT_CODE=%ERRORLEVEL%

REM 7. Log exit code and status
echo [%DATE% %TIME%] Application exited with code %EXIT_CODE% >> logs\startup.log

REM 8. Error Handling
if %EXIT_CODE% neq 0 (
    echo:
    echo ====================================
    echo Application terminated unexpectedly.
    echo Check logs/startup.log for details.
    echo Press any key to exit...
    echo ====================================
    pause >nul
    exit /b %EXIT_CODE%
)

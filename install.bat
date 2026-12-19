@echo off
setlocal enabledelayedexpansion

echo ====================================
echo    Reddit Automation Installer
echo ====================================

set START_TIME=%SECONDS%

REM Create logs folder first so we can redirect logs
if not exist logs mkdir logs

REM Initialize install.log
echo [INSTALL LOG] > logs\install.log
echo Date: %DATE% %TIME% >> logs\install.log

REM 1. Validate project files
echo Checking project files...
if not exist main.py (
    echo Error: main.py is missing!
    echo Please make sure all project files are in this directory.
    echo main.py is missing >> logs\install.log
    pause
    exit /b 1
)
if not exist requirements.txt (
    echo Error: requirements.txt is missing!
    echo Please make sure all project files are in this directory.
    echo requirements.txt is missing >> logs\install.log
    pause
    exit /b 1
)
if not exist config.py (
    echo Error: config.py is missing!
    echo Please make sure all project files are in this directory.
    echo config.py is missing >> logs\install.log
    pause
    exit /b 1
)
echo Project files validated. >> logs\install.log

REM 2. Detect Python
echo Detecting Python...
where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo Python was not found.
    echo Please install Python 3.11 or newer.
    echo Then run install.bat again.
    echo Python not found >> logs\install.log
    pause
    exit /b 1
)

REM 3. Check Python version (>= 3.11)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if %ERRORLEVEL% neq 0 (
    for /f "tokens=2" %%v in ('python -V') do set PY_VER=%%v
    echo Error: Python version is !PY_VER!.
    echo Minimum required version is 3.11.
    echo Please upgrade Python and run install.bat again.
    echo Python version !PY_VER! is older than 3.11 >> logs\install.log
    pause
    exit /b 1
)
for /f "tokens=2" %%v in ('python -V') do set PY_VER=%%v
echo Python version !PY_VER! detected. >> logs\install.log

REM 4. Create Virtual Environment
if exist venv (
    echo Checking existing virtual environment...
    venv\Scripts\python.exe -c "import sys" >nul 2>nul
    if !ERRORLEVEL! neq 0 (
        echo Existing virtual environment is invalid or broken. Recreating...
        echo Existing venv broken. Recreating... >> logs\install.log
        rmdir /s /q venv
        python -m venv venv >> logs\install.log 2>&1
        if !ERRORLEVEL! neq 0 (
            echo Failed to create virtual environment. See logs/install.log.
            pause
            exit /b 1
        )
    ) else (
        echo Virtual environment is valid.
        echo Virtual environment already exists and is valid. >> logs\install.log
    )
) else (
    echo Creating virtual environment venv...
    python -m venv venv >> logs\install.log 2>&1
    if !ERRORLEVEL! neq 0 (
        echo Failed to create virtual environment. See logs/install.log.
        pause
        exit /b 1
    )
)

REM 5. Activate Virtual Environment
echo Activating virtual environment...
call venv\Scripts\activate.bat
if %ERRORLEVEL% neq 0 (
    echo Failed to activate virtual environment.
    echo Activation failed >> logs\install.log
    pause
    exit /b 1
)
echo Virtual environment activated. >> logs\install.log

REM 6. Upgrade pip
echo Upgrading pip...
venv\Scripts\python.exe -m pip install --upgrade pip >> logs\install.log 2>&1
if %ERRORLEVEL% neq 0 (
    echo Warning: Failed to upgrade pip. Continuing...
    echo Pip upgrade failed >> logs\install.log
)

REM 7. Install packages from requirements.txt
echo Installing dependencies...
venv\Scripts\python.exe -m pip install -r requirements.txt >> logs\install.log 2>&1
if %ERRORLEVEL% neq 0 (
    echo Error: Failed to install packages from requirements.txt. See logs/install.log.
    echo Package installation failed >> logs\install.log
    pause
    exit /b 1
)
echo Dependencies installed successfully. >> logs\install.log

REM 8. Create required directories
echo Creating required directories...
for %%d in (credentials reports backups temp screenshots) do (
    if not exist %%d (
        mkdir %%d
        echo Created directory %%d >> logs\install.log
    )
)

REM Save installed packages list to log
echo: >> logs\install.log
echo [INSTALLED PACKAGES] >> logs\install.log
venv\Scripts\python.exe -m pip freeze >> logs\install.log

echo: >> logs\install.log
echo Installation completed successfully. >> logs\install.log

REM 9. Display friendly completion message
cls
echo ====================================
echo    Reddit Automation Installer
echo ====================================
echo  [Yes] Python Found (Version !PY_VER!)
echo  [Yes] Virtual Environment Created
echo  [Yes] Dependencies Installed
echo  [Yes] Project Validated
echo  [Yes] Installation Completed
echo ====================================
echo:
echo The project is ready.
echo From now on, use ONLY run.bat
echo ====================================
echo:
pause

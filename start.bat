@echo off
setlocal EnableExtensions
chcp 65001 >nul 2>&1
cd /d "%~dp0"

if not exist "main.py" (
    echo [ERROR] main.py not found in "%~dp0"!
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [Stalzone Snowman Solver] Creating Python virtual environment...
    python -m venv ".venv"
    if errorlevel 1 (
        echo [ERROR] Python 3.10+ was not found in PATH.
        echo         Install Python 3.12 from https://www.python.org/downloads/
        echo         or download the standalone portable .exe from GitHub Releases.
        pause
        exit /b 1
    )
    echo [Stalzone Snowman Solver] Installing dependencies from requirements.txt...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies from requirements.txt!
        pause
        exit /b 1
    )
)

set "PYTHON_EXE=.venv\Scripts\python.exe"
set "PYTHONW_EXE=.venv\Scripts\pythonw.exe"
set "ARG1=%~1"

if /I "%ARG1%"=="--console" goto :run_console
if /I "%ARG1%"=="--tray" goto :run_tray
if /I "%ARG1%"=="--panel" goto :run_panel
goto :run_default

:run_console
shift
"%PYTHON_EXE%" "main.py" --panel %1 %2 %3 %4 %5 %6 %7 %8 %9
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [Stalzone Snowman Solver] Process exited with code %EXIT_CODE%.
    pause
)
endlocal & exit /b %EXIT_CODE%

:run_tray
shift
if exist "%PYTHONW_EXE%" (
    start "" "%PYTHONW_EXE%" "main.py" %1 %2 %3 %4 %5 %6 %7 %8 %9
) else (
    "%PYTHON_EXE%" "main.py" %1 %2 %3 %4 %5 %6 %7 %8 %9
)
endlocal & exit /b 0

:run_panel
shift
if exist "%PYTHONW_EXE%" (
    start "" "%PYTHONW_EXE%" "main.py" --panel %1 %2 %3 %4 %5 %6 %7 %8 %9
) else (
    "%PYTHON_EXE%" "main.py" --panel %1 %2 %3 %4 %5 %6 %7 %8 %9
)
endlocal & exit /b 0

:run_default
if exist "%PYTHONW_EXE%" (
    start "" "%PYTHONW_EXE%" "main.py" --panel %*
) else (
    "%PYTHON_EXE%" "main.py" --panel %*
)
endlocal & exit /b 0

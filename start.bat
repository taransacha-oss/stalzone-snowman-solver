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

if /I "%ARG1%"=="--console" (
    shift
    "%PYTHON_EXE%" "main.py" --panel %1 %2 %3 %4 %5
    if errorlevel 1 (
        echo.
        echo [Stalzone Snowman Solver] Process exited with code %ERRORLEVEL%.
        pause
    )
) else if /I "%ARG1%"=="--tray" (
    shift
    if exist "%PYTHONW_EXE%" (
        start "" "%PYTHONW_EXE%" "main.py" %1 %2 %3 %4 %5
    ) else (
        "%PYTHON_EXE%" "main.py" %1 %2 %3 %4 %5
    )
) else if /I "%ARG1%"=="--panel" (
    shift
    if exist "%PYTHONW_EXE%" (
        start "" "%PYTHONW_EXE%" "main.py" --panel %1 %2 %3 %4 %5
    ) else (
        "%PYTHON_EXE%" "main.py" --panel %1 %2 %3 %4 %5
    )
) else (
    if exist "%PYTHONW_EXE%" (
        start "" "%PYTHONW_EXE%" "main.py" --panel %*
    ) else (
        "%PYTHON_EXE%" "main.py" --panel %*
    )
)

endlocal

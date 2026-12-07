@echo off
setlocal
cd /d "%~dp0"

set "ACTIVATE=%~dp0.venv312\Scripts\activate.bat"
if not exist "%ACTIVATE%" (
    echo ERROR: Python 3.12 voice environment not found:
    echo   %~dp0.venv312
    echo Create it with: py -3.12 -m venv .venv312
    echo Then install dependencies with:
    echo   .venv312\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

call "%ACTIVATE%"
if errorlevel 1 (
    echo ERROR: Could not activate the Python 3.12 voice environment.
    pause
    exit /b 1
)

python main.py --voice --voice-mode continuous
set "JARVIS_EXIT_CODE=%ERRORLEVEL%"
if not "%JARVIS_EXIT_CODE%"=="0" pause
exit /b %JARVIS_EXIT_CODE%

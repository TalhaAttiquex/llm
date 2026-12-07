@echo off
setlocal
cd /d "%~dp0"

set "ACTIVATE=%~dp0venv\Scripts\activate.bat"
if not exist "%ACTIVATE%" set "ACTIVATE=%~dp0.venv312\Scripts\activate.bat"
if not exist "%ACTIVATE%" (
    echo ERROR: No project Python environment was found.
    echo Expected venv\Scripts\activate.bat or .venv312\Scripts\activate.bat
    pause
    exit /b 1
)

call "%ACTIVATE%"
if errorlevel 1 (
    echo ERROR: Could not activate the project Python environment.
    pause
    exit /b 1
)

python main.py
set "JARVIS_EXIT_CODE=%ERRORLEVEL%"
if not "%JARVIS_EXIT_CODE%"=="0" pause
exit /b %JARVIS_EXIT_CODE%

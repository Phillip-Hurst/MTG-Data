@echo off
REM Double-click to open Matchup Lab in the browser: python mtg.py matchup-lab
REM pyw opens it without a console; py and python keep one open for errors.
cd /d "%~dp0"

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw "%~dp0mtg.py" matchup-lab
    goto done
)

where py >nul 2>nul
if %errorlevel%==0 (
    py "%~dp0mtg.py" matchup-lab
    goto done
)

where python >nul 2>nul
if %errorlevel%==0 (
    python "%~dp0mtg.py" matchup-lab
    goto done
)

echo Could not find Python. Install Python 3.10+ from https://python.org
pause

:done

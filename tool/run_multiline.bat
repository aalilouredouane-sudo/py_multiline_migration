@echo off
rem Multiline man-made CAT model - Windows launcher (optional).
rem Double-click: runs the model on the "inputs" folder next to this file.
rem Drop an input folder on this file: runs the model on that folder.
rem Same as typing: python main.py [path\to\inputs]
setlocal
cd /d "%~dp0"

set "PYTHON="
where py >nul 2>nul && set "PYTHON=py -3"
if not defined PYTHON (
    where python >nul 2>nul && set "PYTHON=python"
)
if not defined PYTHON (
    echo Python was not found. Install Python 3.11 or later from python.org, then run again.
    pause
    exit /b 1
)

%PYTHON% main.py %*
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if "%EXIT_CODE%"=="0" (
    echo Run finished.
) else (
    echo Run finished with errors ^(exit code %EXIT_CODE%^): see the messages above and logs\run.log in the output folder.
)
pause
exit /b %EXIT_CODE%

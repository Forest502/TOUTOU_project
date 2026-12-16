@echo off
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pdfmd gui
) else (
    python -m pdfmd gui
)
if errorlevel 1 pause

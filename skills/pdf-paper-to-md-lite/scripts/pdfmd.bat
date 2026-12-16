@echo off
setlocal
set "SKILL_DIR=%~dp0"
set "PYTHONPATH=%SKILL_DIR%;%PYTHONPATH%"
if exist "%SKILL_DIR%..\.venv\Scripts\python.exe" (
    "%SKILL_DIR%..\.venv\Scripts\python.exe" -m pdfmd %*
) else (
    python -m pdfmd %*
)

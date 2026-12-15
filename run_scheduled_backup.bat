@echo off
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo OfficeFlow virtual environment not found.
    echo Run run.bat once and install requirements before scheduling backups.
    exit /b 1
)

.venv\Scripts\python.exe run_scheduled_backup.py
exit /b %errorlevel%

@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if errorlevel 1 goto no_python_launcher

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 goto old_python

if not exist .venv\Scripts\python.exe (
    echo Creating Python virtual environment...
    py -3 -m venv .venv
    if errorlevel 1 goto error
)

call .venv\Scripts\activate.bat
if errorlevel 1 goto error

python -c "import flask, dotenv, psycopg, psycopg_pool, supabase, cryptography" >nul 2>&1
if errorlevel 1 (
    echo Installing OfficeFlow packages. Internet is required for first setup...
    python -m pip install --upgrade pip
    if errorlevel 1 goto error
    python -m pip install -r requirements.txt
    if errorlevel 1 goto error
)

echo.
echo OfficeFlow is starting...
echo Open http://127.0.0.1:5000 in your browser.
echo Press CTRL+C to stop.
echo.
python app.py
if errorlevel 1 goto error
exit /b 0

:no_python_launcher
echo Python Launcher not found. Install Python 3.10 or newer and enable the Python Launcher.
goto error

:old_python
echo Python 3.10 or newer is required. Python 3.12 is recommended.
goto error

:error
echo.
echo OfficeFlow could not start. Check the error above and the README troubleshooting section.
pause
exit /b 1

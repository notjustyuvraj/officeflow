@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
    echo Virtual environment not found. Run run.bat once first.
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat
if not exist .env (
    echo .env not found. Copy .env.example to .env and add your Supabase settings first.
    pause
    exit /b 1
)
echo This will copy your local records to the Supabase database configured in .env.
echo The local database and uploads will not be changed.
echo Make sure the destination Supabase database is empty.
pause
python migrate_to_cloud.py --source instance\officeflow.db
if errorlevel 1 (
    echo Migration did not complete. Read the message above.
) else (
    echo Migration completed. Verify records and attachments on your deployed portal.
)
pause

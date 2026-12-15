# Testing OfficeFlow

Install the project dependencies before running the full suite:

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The suite includes role, attendance/geofence, meetings, startup/mentor, inventory, profile, UI, security, backup and migration regressions. `tests/test_meetings.py` skips itself when Flask dependencies are unavailable; a skipped module is not a passing live HTTP test.

For a basic syntax check:

```powershell
python -m compileall -q app.py officeflow_security.py migrate_founder_attendance.py migrate_meetings.py migrate_to_cloud.py run_scheduled_backup.py
```

The GitHub Actions workflow installs `requirements.txt`, compiles the main Python modules and runs the full unittest suite on Python 3.12 for pushes and pull requests.

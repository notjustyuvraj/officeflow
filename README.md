# OfficeFlow

**Office & Startup Incubation Management Portal**  
**Current source release: 2.12.4 — GitHub preparation and setup hardening**

OfficeFlow brings office operations and startup incubation workflows into one role-based web application. It is designed for one organization, not as a multi-tenant SaaS for unrelated companies.

Brand identity: geometric OF monogram · **Work · Innovate · Grow** · Navy `#102B55` · Gold `#D6AD50` · White `#FFFFFF`.

## Main capabilities

- **Five roles:** Admin, Executive, Intern, Founder and Mentor, each with role-specific dashboards and backend-enforced permissions.
- **Office attendance:** check-in/check-out using browser geolocation, a configured office geofence and a daily office code; monthly attendance summaries and Google Maps directions.
- **Meetings:** Internal and confidential Startup meetings, attendees, minutes, action items, protected attachments and downloadable ICS invites with a 30-minute calendar alarm.
- **Tasks and work reports:** task assignment, deadlines, progress updates, daily reports, attachments and review workflows.
- **Startup incubation:** startup profiles, founders, milestones, support requirements, meeting requests and mentor assignments.
- **Inventory:** Admins and Executives manage stock and issue/return items; Interns may request items. Founder and Mentor inventory access is disabled.
- **Profiles and teammates:** profile photos and personal details; the teammate directory is limited to Admin, Executive and Intern accounts.
- **Operations:** CSV exports, support tickets, help articles, in-app notifications, audit records, analytics, personal-data export and backup/restore.

## Technology

- Python 3.10+ (Python 3.12 recommended)
- Flask, Jinja templates, HTML/CSS/JavaScript
- SQLite for local development
- Supabase PostgreSQL and private Supabase Storage for cloud mode
- Gunicorn for Render deployment

## Run locally on Windows

1. Install Python 3.10 or newer and make sure the Python Launcher (`py`) is available.
2. Extract the project and open PowerShell in the project folder.
3. Copy the example environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

4. Keep `DATABASE_URL`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` blank for local SQLite mode. Leave `SECRET_KEY` blank locally; OfficeFlow generates a persistent local key in `instance/secret_key.txt`.
5. Start the app:

   ```powershell
   .\run.bat
   ```

6. Open <http://127.0.0.1:5000>.

`run.bat` creates `.venv`, installs `requirements.txt` if needed, and starts the Flask development server. Keep the terminal open while using the local site.

### Manual virtual environment setup

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

## Configuration reference

Use `.env.example` as the complete variable template. Never put real values in that file.

| Variable | Local | Cloud |
|---|---|---|
| `DATABASE_URL` | Blank; uses `instance/officeflow.db` | Supabase PostgreSQL Session Pooler URL |
| `SECRET_KEY` | May be blank; local key file is generated | Required strong random secret; keep stable |
| `APP_TIMEZONE` | `Asia/Kolkata` | `Asia/Kolkata` |
| `SUPABASE_URL` | Blank | Supabase Project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Blank | Private server-side Supabase key only |
| `SUPABASE_BUCKET` | `officeflow-uploads` default | Create this private Storage bucket |
| `FORCE_HTTPS` | Blank | Normally handled by Render's trusted HTTPS proxy; enable only when proxy setup is understood |
| `INITIAL_ADMIN_SETUP_TOKEN` | Blank; first Admin setup restricted to localhost | Required temporarily for first Admin setup; remove after setup |
| `SMTP_*` | Optional; blank disables mail | Configure a mail provider for password-reset and queued notification emails |
| `OFFICEFLOW_BASE_URL` | Blank | Exact HTTPS origin, e.g. `https://officeflow.onrender.com`, no trailing slash |
| `ANALYTICS_RETENTION_DAYS` | `180` | `180` by default |
| `AUDIT_RETENTION_DAYS` | `365` | `365` by default |

Generate a secret with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`OFFICEFLOW_INSTANCE_DIR`, `OFFICEFLOW_UPLOAD_DIR`, `HOST` and `PORT` are optional overrides; normally leave them unset. Local Flask defaults to `127.0.0.1` so it is not exposed to the whole Wi-Fi network. For phone GPS testing, use a temporary HTTPS tunnel such as Cloudflare Tunnel rather than exposing the local HTTP server.

## Run tests

Install the requirements, then run:

```powershell
python -m unittest discover -s tests -v
```

Or run the basic Python syntax check:

```powershell
python -m compileall -q app.py officeflow_security.py migrate_founder_attendance.py migrate_meetings.py migrate_to_cloud.py run_scheduled_backup.py
```

The full test suite includes route-level tests in `tests/test_meetings.py`. If Flask dependencies are missing, that module skips itself; a skipped test module does not mean the live application routes were tested. GitHub Actions is configured to install requirements and run the suite on Python 3.12 for pushes and pull requests.

See [`docs/TESTING.md`](docs/TESTING.md) for details.

## Deploy to Render + Supabase

1. Create a Supabase project and create a **private** Storage bucket named `officeflow-uploads`.
2. In Supabase, copy the PostgreSQL **Session Pooler** connection string, Project URL and server-side Secret/service-role key.
3. Push this source to a private GitHub repository. Do not commit `.env`, database files, uploads, backups or keys.
4. In Render, create a Web Service from the repository. `render.yaml` provides the base build/start/health-check configuration.
5. Configure the environment variables in Render's dashboard: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SECRET_KEY`, `INITIAL_ADMIN_SETUP_TOKEN` (temporary), `SUPABASE_BUCKET`, `APP_TIMEZONE` and `OFFICEFLOW_BASE_URL`. Configure SMTP variables only if email is needed.
6. Deploy and confirm `/health` is successful.
7. For an existing local installation, back up `instance/` and `uploads/`, ensure the Supabase database is empty, configure the cloud values in a local `.env`, then run `migrate_to_cloud.bat` or:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   python migrate_to_cloud.py --source .\instance\officeflow.db
   ```

8. Verify users, roles, attendance, meetings, startups, tasks, inventory, profiles and attachments in the cloud app before switching users to it. Keep the original local copy until verification and restore testing are complete.

Do not run a migration into a database that already contains OfficeFlow data; the migration deliberately expects an empty destination to avoid overwriting records.

## Backups and scheduled work

`run_scheduled_backup.py` dispatches queued notification emails, performs the once-per-day backup check and retention cleanup. Schedule it every five minutes using Windows Task Scheduler on an always-on machine or an appropriate cloud Cron service. On Windows, run `run.bat` once first to create `.venv`, then configure `run_scheduled_backup.bat` in Task Scheduler.

Render Free web services can sleep, so the web process alone cannot guarantee that scheduled jobs will run. Keep independent database and file backups and test restoration against a separate environment before relying on them.

## Security and data handling

- Never commit `.env`, secrets, SQLite databases, user uploads, backup archives or private credentials.
- Keep the Supabase server key on the backend only and keep the Storage bucket private.
- Keep `SECRET_KEY` stable across deployments; changing it invalidates sessions and can make encrypted TOTP secrets unreadable.
- Use HTTPS for deployed login and mobile GPS attendance. Geofence + daily code is a practical attendance control, not tamper-proof proof of physical presence.
- OfficeFlow is a **single-organization** application. It does not implement tenant separation for multiple unrelated customer companies.
- Review the privacy notice, lawful basis, retention periods, access requests and contact details for your organization. The included privacy notice is a template, not legal advice or a compliance certification.
- See [`SECURITY.md`](SECURITY.md) and [`docs/PRE_DEPLOYMENT_CHECKLIST.md`](docs/PRE_DEPLOYMENT_CHECKLIST.md).

## Repository hygiene

The `.gitignore` excludes environment files (except `.env.example`), local databases, `instance/`, uploads, backups, logs, Python virtual environments, bytecode and IDE caches. Check `git status` and staged changes before every commit. If a secret is ever committed, rotate it; deleting it in a later commit does not make it safe again.

This repository does not include an open-source licence. Keep it private unless the owner deliberately chooses and adds a licence.

## Project layout

```text
OfficeFlow/
├── app.py
├── officeflow_security.py
├── requirements.txt
├── .env.example
├── .gitignore
├── render.yaml
├── run.bat
├── run_scheduled_backup.py
├── migrate_meetings.py
├── migrate_to_cloud.py
├── templates/
├── static/
├── tests/
├── docs/
└── .github/workflows/tests.yml
```

## Brand assets

Official logo variants, symbol, favicon and app icons are under `static/images/`. See [`BRAND_GUIDELINES.md`](BRAND_GUIDELINES.md).

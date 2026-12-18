# Navrachna Foundation Portal (NFED) — OfficeFlow 2.12.8

Flask + Jinja portal for the Navrachna Foundation's incubation and office operations. This release keeps the existing application architecture and focuses on reducing avoidable PostgreSQL round trips and improving repeat page loads.

## Main modules

- Role-based workspaces: Admin, Executive, Intern, Founder and Mentor
- Attendance with office geofence / GPS verification
- Meetings, startup meetings and attendance
- Startup portfolio, milestones, requirements and mentor assignment
- Tasks, daily work reports and reviews
- Inventory requests, assignments and returns
- Documents, notifications, support and audit logs
- Analytics, backups and administration

## Technology

- Python / Flask / Jinja
- Gunicorn on Render
- PostgreSQL through Supabase (Psycopg 3 + a bounded connection pool)
- Supabase Storage for private uploaded files

## Local setup (Windows PowerShell)

1. Install Python 3.12 or newer.
2. Create an environment: `py -3 -m venv .venv`
3. Activate it: `.\.venv\Scripts\Activate.ps1`
4. Install dependencies: `python -m pip install -r requirements.txt`
5. Copy `.env.example` to `.env` and set local values. Never commit or share `.env`.
6. For isolated local testing, leave `DATABASE_URL` empty to use a local SQLite database. To test against Supabase, set the PostgreSQL URL and Supabase server-side credentials in `.env`; avoid destructive operations against production.
7. Run: `python app.py`
8. Open `http://127.0.0.1:5000`.

## Tests

```powershell
python -m py_compile app.py officeflow_security.py migrate_to_cloud.py
python -m unittest discover -s tests -v
```

## Render deployment

The Render Blueprint uses `gunicorn --workers 1 --threads 4 --timeout 120 app:app`. Set environment variables in Render's dashboard; do not put production secrets in `render.yaml` or source control. The PostgreSQL connection pool defaults to a maximum of four connections.

Page-view telemetry is disabled by default (`ENABLE_PAGE_VIEW_ANALYTICS=false`) to avoid a blocking database write on each page request. Set it to `true` only if the Admin page-view analytics are needed more than response speed. Search analytics and operational audit logs are unchanged.

## Performance notes

See [docs/PERFORMANCE_REVIEW.md](docs/PERFORMANCE_REVIEW.md). A regional mismatch between Render and Supabase still adds network latency; pooling and query consolidation reduce the number of round trips but do not eliminate cross-region travel or Render Free cold starts.

## Security / data safety

- Do not commit `.env`, `.git` bundles containing sensitive history, local databases, backups or uploaded files.
- Keep Supabase service-role credentials server-side only.
- The optimized application does not migrate, truncate or delete existing production records.
- Schema initialization adds indexes with `CREATE INDEX IF NOT EXISTS`; review changes in a staging environment before production deployment.

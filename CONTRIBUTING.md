# Contributing to OfficeFlow

OfficeFlow is a single-organization office and startup-incubation portal. Keep changes incremental and preserve existing role permissions and workflows.

## Local setup

1. Install Python 3.10 or newer (Python 3.12 is recommended).
2. Copy `.env.example` to `.env` for local configuration. Keep `DATABASE_URL` and Supabase credentials blank when using local SQLite.
3. Run `run.bat` on Windows, or create a virtual environment and install `requirements.txt` manually.
4. Run `python -m unittest discover -s tests -v` before submitting changes.

## Change guidelines

- Enforce authorization on the backend, not only by hiding UI controls.
- Do not commit real user data, local databases, uploads, backups, or secrets.
- Add regression tests for role permissions, migrations and data access when changing those areas.
- Back up and test migrations on a copy before applying them to existing data.
- Keep user-facing pages responsive and consistent with the OfficeFlow brand palette.
- Update `CHANGELOG.md` and `README.md` when a change affects setup, configuration or user workflows.

## Pull requests

Describe the problem, the change, affected roles, migration impact, and the tests executed. Clearly state any test or environment that could not be verified.

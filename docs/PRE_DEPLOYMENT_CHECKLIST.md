# OfficeFlow pre-deployment checklist

## Source repository
- [ ] `.env` is not tracked; `.env.example` contains placeholders or blanks only.
- [ ] No database, backup ZIP, private upload, log, token, private key or credential file is staged.
- [ ] Repository access is private unless a deliberate open-source licence and data/security review have been completed.
- [ ] GitHub Actions completes successfully.

## Application and accounts
- [ ] Admin, Executive, Intern, Founder and Mentor login/logout work.
- [ ] Role restrictions are tested through direct URL/API requests, not only the UI.
- [ ] First Admin setup is protected and the temporary setup token is removed after setup.
- [ ] Password reset email links use the exact HTTPS `OFFICEFLOW_BASE_URL`.
- [ ] Optional 2FA works and recovery instructions are stored safely.

## Data and files
- [ ] A full database and uploads backup exists outside the application directory.
- [ ] Restore has been tested against a separate test database/project.
- [ ] Supabase Storage bucket is private.
- [ ] SQLite-to-Supabase migration has been tested on a copy and the destination is empty.
- [ ] Existing profiles, attendance, reports, meetings, startup records, inventory, documents and attachments are verified after migration.

## Hosting and security
- [ ] Render environment variables are configured in the provider dashboard, not committed to Git.
- [ ] `SECRET_KEY` is strong and remains stable across deployments.
- [ ] `DATABASE_URL` uses the Supabase Session Pooler connection string with TLS.
- [ ] `SUPABASE_SERVICE_ROLE_KEY` is kept server-side only.
- [ ] HTTPS works; session cookies are Secure, HttpOnly and SameSite.
- [ ] Login and password-reset rate limiting work.
- [ ] Data handling, retention and contact details have been documented and reviewed by the organization outside the portal.
- [ ] Logs and backup access is restricted.

## Operational readiness
- [ ] `/health` succeeds against the production database.
- [ ] Scheduled backup and security-retention worker is configured on an always-on scheduler or supported Cron service.
- [ ] Backup completion and failure alerts are monitored.
- [ ] A backup restore and incident recovery procedure is documented.
- [ ] Mobile GPS attendance is tested using the production HTTPS URL and real devices.
- [ ] A staging deployment has passed smoke tests before real users are invited.

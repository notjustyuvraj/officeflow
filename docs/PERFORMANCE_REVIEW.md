# NFED / OfficeFlow performance review — 2.12.8

## Summary

The evidence points to multiple causes rather than one slow page or one oversized image. The largest confirmed causes in the uploaded source were database round-trip overhead, region distance, repeated request hooks and Render Free cold starts.

## Evidence from the deployed configuration and measurements

- The Render dashboard screenshot shows the service region as **Oregon (US West)**.
- The Supabase connection host supplied earlier in the support session is `aws-0-eu-west-2.pooler.supabase.com`, which identifies the London (`eu-west-2`) pooler region. The application and database therefore communicate across regions. This increases round-trip time for every sequential query.
- The service is on Render's Free plan; Render displays a spin-down warning. The health test observed 15.09 seconds on the first request, followed by 1.49 and 2.25 seconds on the next two requests. The first request is consistent with an instance wake-up; the later results show that warm database-backed requests still have measurable latency.

## Confirmed code-level causes in the uploaded project

1. **A new PostgreSQL connection was opened for every `db_session()`.** `connect_db()` called `psycopg.connect(...)` directly. The page lifecycle creates multiple independent `db_session()` contexts, so it repeatedly paid connection setup and TLS/network costs.
2. **Authenticated static assets triggered a database user lookup.** The `load_user` hook ran for `/static/...` requests as well as normal pages. That meant CSS, logos and images could each cause an unnecessary database connection and user query.
3. **The shared template context added two more database calls.** On every rendered page, `inject_globals()` queried unread notifications and also called `setup_needed()`, even for a logged-in user.
4. **Every authenticated GET inserted an analytics row synchronously.** `record_page_view()` called `log_analytics()` and opened another database session on each page view.
5. **The Admin dashboard issued 18 sequential SQL statements.** With Render in Oregon and Supabase in London, serial statements amplify network round-trip latency.
6. **Admin housekeeping ran on every authenticated Admin request.** The daily-backup status and retention marker were checked repeatedly even after the daily work had already been done. The first Admin request of a day may also create and upload a backup.
7. **Static assets had no explicit browser cache lifetime.** Repeat visits could revalidate assets more often than necessary.

## Changes in 2.12.8

- Added a small Psycopg connection pool (default maximum: four connections).
- Static files and `/health` no longer load the authenticated user from PostgreSQL.
- Unread notification count is retrieved as a scalar subquery in the same user lookup. Authenticated template renders no longer run the setup-state query.
- Page-view analytics is opt-in and disabled by default. To restore it, set `ENABLE_PAGE_VIEW_ANALYTICS=true` in Render. This affects page-view telemetry only; search analytics and business audit events remain active.
- Admin housekeeping is cached once per local day per Gunicorn worker.
- Dashboard KPI counts are combined into one SQL statement; the five detail queries remain separate.
- Added indexes for common date/status filters and analytics aggregation.
- Static assets receive a 7-day cache lifetime. When changing static assets, bump the version query strings in `templates/base.html` to invalidate browsers' caches.

## What these changes cannot fix

- **Render Free spin-down:** a cold start remains until the service is kept continuously running on an always-on plan.
- **Cross-region latency:** the best long-term architecture is to place the application and database in the same or nearby region. Moving the existing Render service may require creating a new service and verifying it before switching traffic; do not delete the current service or Supabase project during that process.
- **One-time daily backup:** the first Admin request when the daily backup is due may still take longer because the backup is generated and uploaded.

## Safe rollout checklist

1. Keep a full project backup and current Supabase backup.
2. Apply this code update in a local copy, never overwrite `.env`, `instance`, `uploads` or backups.
3. Install the updated requirements (includes `psycopg-pool`).
4. Run Python compilation and the full unittest suite.
5. Test login, each role's dashboard, attendance, meetings, tasks, documents, storage downloads, backup and `/health` in a staging environment if available.
6. Deploy to the existing Render service only after local checks pass.
7. Compare warm `/health` and real page timings before and after.

## Important archive hygiene finding

The ZIP supplied for review included a populated `.env`, `.git`, `.venv`, `instance` and `uploads` directories. These do not belong in a source-code distribution. The clean package excludes all of them and includes an empty `.env.example` instead. The supplied `.env` had non-empty database and Supabase secret values; do not redistribute the original ZIP. If it was shared outside your private development environment, rotate the database password and Supabase secret key.

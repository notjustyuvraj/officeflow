# Changelog

## 2.12.3 — Official geometric brand identity
- Adopted the selected geometric OF monogram as the official OfficeFlow mark.
- Added primary and reverse SVG wordmarks, symbol variants, app icon and favicon.
- Updated top navigation, slide-out sidebar footer, login hero and site footer to use the logo assets.
- Standardized the core brand palette to Navy `#102B55`, Gold `#D6AD50` and White `#FFFFFF`, with supporting blue shades.
- Added a brand guide and updated static asset versioning for cache refresh.

## 2.12.2 — Table heading layout fix
- Improved table panel heading spacing and responsive layout.

# OfficeFlow 2.12.1 — Password-reset URL and recovery hardening

- Password-reset emails now use the configured `OFFICEFLOW_BASE_URL` HTTPS origin in cloud deployments instead of trusting the incoming request Host header.
- Cloud password-reset links are not issued until a valid HTTPS portal origin is configured.
- Password reset requests are rate-limited by both source IP and normalized email address.
- Full backup restore now creates a downloadable pre-restore safety snapshot before replacing records and records the restore in the audit log.
- Admins can download stored daily and pre-restore snapshots from Backup history. The cloud migration also copies on-server daily/pre-restore ZIPs to Supabase Storage and marks missing/manual-browser backups accurately.
- Personal data export is now a ZIP with JSON records plus the user's profile photo, daily-report attachments and documents they uploaded (where files remain available).
- `.env.example` no longer contains a placeholder public URL that could accidentally be copied into notification emails.

# OfficeFlow 2.12.0 — Security and operations hardening

## Added
- Rate-limited initial Admin setup; local bootstrap is restricted to localhost, and cloud setup requires `INITIAL_ADMIN_SETUP_TOKEN`.
- Personal activity page and per-account JSON data export (password hashes, 2FA secrets and other authentication secrets are excluded).
- Profile edits/photo removal, founder request reviews and founder milestone updates now add audit events; request reviews notify the founder.
- Optional SMTP notification outbox with retry/backoff, Admin delivery status/retry page, and explicit current-site URL resolution through `OFFICEFLOW_BASE_URL`.
- Notification outbox is included in backup/restore and SQLite-to-Supabase migration, including migration from early outbox rows without the `link` field.
- Windows Task Scheduler helper `run_scheduled_backup.bat`; the scheduled script dispatches notification emails, runs the daily backup check and applies retention cleanup.
- Privacy/account-data support-request category and an expanded privacy notice.

## Improved
- Optional HTTPS redirect via `FORCE_HTTPS`; Render configuration enables it. Secure cookies use explicit truthy parsing for this setting.
- Daily backups retain the newest 30 completed daily files by default; cleanup errors are logged and database records are kept when file deletion fails.
- Default Help Center articles are seeded independently and idempotently, including on existing installations.

## Important deployment notes
- Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, and `OFFICEFLOW_BASE_URL` to use email notifications. In-app notifications work without SMTP.
- Schedule `run_scheduled_backup.py` every 5 minutes on an always-on scheduler for queued email delivery and a daily backup check. An activity-triggered backup may also occur on the first Admin request each day, but is not a replacement for an external scheduler.
- Keep `SECRET_KEY` stable: it protects sessions and encryption of optional TOTP secrets.
- OfficeFlow remains a single-organization portal, not a multi-tenant customer SaaS. Optional CRM/billing/ecommerce/ERP sync, SSO, translations and a community forum remain out of scope.
- The privacy notice is a template, not legal certification. The operating organization must review legal basis, retention and local-law obligations.

## Verification
- Dependency-free tests, SQLite schema/migration checks, Jinja template parsing, Python compilation and package integrity are run for this release.
- Flask route, SMTP provider, PostgreSQL/Supabase, real backup restore, browser and load tests must still be run in an environment with the required dependencies and service credentials.

---

# OfficeFlow 2.8.1 — Slide-out navigation refresh

## Changed
- Simplified the top navigation to the OfficeFlow brand/heading, page search, and user profile menu.
- Moved every role-specific navigation link into a left slide-out workspace sidebar.
- Added a backdrop, close button, Escape-to-close behavior, active-page styling, and responsive drawer sizing for desktop and mobile.
- Moved Change Password and Log out into the profile dropdown.
- Kept the existing role-based destinations for Admin, Intern, Executive, Founder and Mentor.
- Page search remains in the top bar; typing filters the current role's sidebar links and opens the drawer with matching results. Enter opens the first matching page; Ctrl+K / Cmd+K focuses search.
- No routes, permission rules, database schema, attendance logic, or stored data were changed.

## Verification
- 33 tests passed; 1 Flask integration module skipped because Flask is not installed in this build environment.
- All 30 Jinja templates parsed; all 15 Python files compiled.
- Base template rendered for Admin, Intern, Executive, Founder and Mentor roles.
- Inline navigation JavaScript passed Node syntax validation.
- CSS parsed with zero syntax errors.

---

## OfficeFlow 2.7.0 — Executive Panel

- Added a dedicated `executive` user role with its own `/executive` dashboard route.
- Executive dashboard reuses the Intern workspace and provides the same staff features: office GPS + daily-code check-in/out, personal attendance, assigned tasks, meeting visibility when permitted, and daily work reports.
- Added Admin → Executives to create, enable and disable executive accounts.
- Added an Executive count and management link to the Admin dashboard.
- Executives can be assigned tasks and invited to internal/startup meetings as internal attendees.
- Admin attendance and CSV/report labels include both Interns and Executives.
- Added a safe SQLite users-table migration that retains user IDs, password hashes, attendance, reports and other foreign-key relationships; backs up the existing database before migration.
- Updated PostgreSQL role constraint to include `executive`.
- Existing Admin, Intern, Founder and Mentor permissions remain separate. Executive accounts do not gain Admin, Founder or Mentor privileges.

# OfficeFlow 2.6.0

## Added
- Admin office-check-in settings now show the saved office coordinates and a **Open pin in Google Maps** action.
- Added **Get directions** using the saved office coordinates as the destination.
- Google Maps links update live when the Admin captures the device's current location or edits latitude/longitude, before saving.
- Intern dashboard now displays **View office on Google Maps** and **Get directions** after an Admin configures the office location.
- Added clear copy explaining that the device used on the Admin settings page supplies the GPS reading; the Admin should capture it while physically at the office and verify the Google Maps pin before saving.

## Preserved
- No database schema changes. Existing attendance records, users, meetings, startups, mentors, founders, tasks and reports remain unchanged.
- Office geofence and daily office-code verification remain the authority for intern check-in.

## Verification
- 21 tests passed; one Flask route integration test module skipped because Flask is not installed in this build environment.
- Python syntax passed; all 29 Jinja templates parsed; the updated Admin and Intern page JavaScript passed Node syntax checking.
- Real device GPS and Google Maps opening still require checking from the office device in a browser.

---

# OfficeFlow 2.5.0

## Fixed
- Intern check-in panel no longer hides the button when office GPS coordinates are not configured. It shows the button in a disabled state with an explicit Admin setup message; once the office is configured, the button activates.
- The geolocation request remains directly in the Check In tap handler. If the office is configured but the office PIN is blank/invalid, GPS permission is still requested first and the user is then prompted to enter the daily code.

## Improved
- Intern dashboard: clearer attendance state, check-out state, shortcuts to tasks/reports/meetings, and responsive check-in panel.
- Admin dashboard: live startup journey stage pipeline, founder requirement/meeting request notices, mentor assignment coverage and dynamic focus-domain tags.
- Founder dashboard: visual startup journey and assigned mentor summary.
- Dashboard structure takes inspiration from the Navrachna Foundation site's public announcements, startup journey, focus areas and mentorship/support sections; OfficeFlow's own data and white/blue/gold design are retained.

## Preserved
- Existing database schema and records; this release requires no schema migration.
- Existing Admin, Intern, Founder and Mentor roles and all meeting, task, report, startup, mentor, attendance, CSV and backup workflows.
- Office-only geofence and daily office code verification.

## Verification
- 17 dependency-free/unit and template regression tests passed; the Flask route integration test module was skipped because Flask is not installed in the build environment.
- Python AST/syntax parse passed for 12 Python files.
- Jinja syntax passed for all 29 templates.
- Template `url_for` endpoint audit passed (49 referenced endpoints; Flask's built-in `static` endpoint excluded).
- Inline JavaScript syntax passed for 4 script blocks.
- Real phone/browser geolocation permission prompt and full live Flask route execution still require deployment/testing with installed dependencies on HTTPS.

---

# OfficeFlow 2.4.0

## Frontend refresh
- Refreshed the frontend with a consistent white, deep-blue and gold visual system.
- Added a locally bundled, original office/interior background photograph. The image contains no people and is used on the login hero and page-heading banners.
- Redesigned the sign-in page into a responsive two-column hero with a clear office/incubation message and login card.
- Updated the top navigation, brand treatment, buttons, forms, tables, status pills, cards, spacing, shadows and mobile layouts.
- Kept the existing Admin, Intern, Founder and Mentor workflows, routes, data model and permissions unchanged.

## Design reference
- Used the public E-Cell ITSEC website (https://ecellitsec.in/) as a contextual reference for its entrepreneurship-cell, student-startup and incubation focus. This release does not reuse its logo or copy its page content.
- The design uses only white, blue and gold hues. No human photos are included.

---

# OfficeFlow 2.3.0

## Added
- Founder dashboard support-requirement form with category, priority, description, status, and Admin response.
- Founder meeting-request form with preferred date/time and message.
- Admin Startup requests page to review, respond to, and schedule founder meeting requests.
- Founder email is prefilled in external attendee emails when a meeting is scheduled from a founder request, so the downloadable ICS includes the founder contact when configured.
- Admin mentor management: create, disable/enable, assign active mentors to startups, and see assignments.
- Mentor role and restricted dashboard listing only startups assigned to the signed-in mentor.
- Mentor assignment, founder requirements, and meeting requests included in cloud migration and backup/restore.
- Mobile geolocation permission state diagnostics on Intern check-in and Admin office-location setup pages.
- Geolocation API is invoked directly from the user's button tap, before office-code validation; added explicit geolocation Permissions-Policy response header.

## Fixed
- Improved mobile location help for insecure HTTP origins, browsers with previously denied permission, browsers with existing permission, in-app browsers, GPS-unavailable errors, and timeouts.
- Prevent scheduling a meeting request that has already been declined.
- Use a direct `timedelta` import when pre-filling a one-hour meeting from a founder request.

## Preserved
- Existing Admin and Intern accounts, attendance, daily work reports, tasks, meeting records, startup profiles/milestones, CSV exports, backup/restore, and Render + Supabase support.
- Existing SQLite data is migrated in place with a timestamped backup before schema upgrades.

## Verification
- Dependency-free unit/regression tests cover founder/mentor role migration, office geofence helper calculations, meeting schema migration, mobile geolocation UI behavior, founder request forms/routes, mentor assignment, cloud migration table coverage.
- Python syntax and Jinja template parsing are checked in the release build.
- Full live Flask/PostgreSQL and real-device browser prompt tests require installing dependencies and testing on a physical phone over HTTPS.

## OfficeFlow 2.8.0 — Interactive SaaS dashboard refresh

- Added responsive collapsible mobile navigation, a page quick-find filter, accessible menu controls and dismissible flash messages.
- Replaced the task table with an interactive Kanban-style workboard: status lanes, task search, priority filters, counts, quick status forms and drag/drop status updates.
- Drag/drop updates reuse the existing task detail POST route and its permission checks. Non-admin staff can only move their own tasks to the two permitted statuses: In Progress or Submitted.
- Added List / Calendar views to the Meetings page, with month navigation, today shortcut, internal/startup event colours and links into existing meeting details.
- Added database-backed Admin dashboard analytics for attendance coverage, report submissions, task status distribution and mentorship attention items.
- Added staff dashboard summary cards, one-tap quick actions, task completion progress and a lazy-loaded Google Maps office preview when an office pin is configured.
- Added small interactions: nav quick-find, mobile navigation toggle, dismissible status messages and responsive task/calendar layouts.
- Preserved the established white, deep-blue and gold visual palette and the locally bundled empty office-interior photo. No people images or external image hotlinks were added.
- No schema changes were required. Existing authentication, role permissions, office geofencing, meetings, startups, mentors, founder requests, attendance, tasks, reports, backup and exports continue to use their existing routes and data.


## 2.9.0 — Simple Inventory Management
- Added a lightweight Inventory section in the slide-out sidebar.
- Admins and Executives can add/edit/archive items, issue items directly, fulfil or reject requests, and record returns.
- Interns, Founders and Mentors can submit item requests and view only their own requests and issued items.
- Added inventory stock, requests and assignments tables with SQLite and PostgreSQL schemas.
- Included inventory records in backup/restore and SQLite-to-Supabase migration.
- No existing attendance, meeting, startup or role workflows were intentionally changed.


## 2.9.1 - Inventory role visibility
- Removed Inventory / Request items from Founder and Mentor navigation.
- Restricted inventory page and item-request submission to Admin, Executive and Intern roles.
- Preserved Admin/Executive inventory management and Intern request-only access.
- Added regression tests for navigation and backend access restrictions.


## 2.10.0 - Profiles and Teammates Directory
- Added My Profile for Admin, Executive, Intern, Founder and Mentor accounts.
- Added secure JPG/PNG/WEBP profile photo upload, preview, replacement and removal.
- Reused the same profile photo in the top navigation, sidebar identity card and meeting attendee list.
- Added Teammates directory for Admin, Executive and Intern roles only.
- Added email, phone, address, designation and read-only joining date; no department, About Me or documents section.
- Included profile fields and photos in backup/restore and local-to-Supabase migration.

## OfficeFlow 2.11.0 — Executive operations

- Executives can assign tasks to active Intern accounts; Admins retain the ability to assign tasks to Interns and Executives.
- Executives can see and review daily work reports submitted by Interns, including permitted report attachments. Admins retain access to all staff reports.
- Executives can view the startup portfolio and use a dedicated mentor-assignment form on startup profiles. They can assign or clear an active mentor assignment.
- Executive startup access is deliberately limited: only Admins can create startups, edit startup profiles, create/disable founder accounts, add/update milestones, and manage mentor accounts.
- Executive task workboard shows tasks assigned to the Executive plus Intern tasks created by that Executive. Backend ownership checks enforce the same access.
- Added regression tests for delegated Executive permissions and Admin-only boundaries.
- No database schema migration is required.

## OfficeFlow 2.12.2
- Fixed headings inside edge-to-edge table panels being too close to the panel border and appearing visually clipped.
- Added consistent inner padding, eyebrow line-height, title spacing, description wrapping and a clean divider before tables.
- Applied the fix globally to table panels with headings, including Inventory Master List, Item Requests, Current Loans, personal inventory tables and Email Delivery.
- Added mobile-specific spacing and typography adjustments.
- No routes, permissions, database schema or business logic changed.

## OfficeFlow 2.12.4 — GitHub preparation

- Strengthened `.gitignore` for environment variants, secrets, local data, database and ZIP backups, logs, IDE files, caches and build output.
- Replaced example cloud credential placeholders with blank values; documented local auto-generated secret behavior and cloud-only configuration.
- Added `.gitattributes` and `.editorconfig` for consistent line endings and formatting.
- Added GitHub Actions CI to install dependencies, compile Python modules and run the full unittest suite on Python 3.12.
- Added security reporting guidance, contribution instructions, testing notes and a consolidated pre-deployment checklist.
- Cleaned root documentation and removed stale release-specific test artifacts from the source package.
- Updated Windows startup checks to verify Python 3.10+ and all direct runtime imports.
- No application database schema or user data changes.

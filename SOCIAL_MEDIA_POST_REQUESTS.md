# Social media post requests (2.12.17)

## Request lifecycle

1. A Founder submits a social media post request from the Founder Portal. The request is linked to the Founder account's startup.
2. Every active Admin and Executive receives an in-app notification. When SMTP is configured, notification emails are queued as well.
3. Admins and Executives review requests from Requests → Social media post requests. They can keep a request In Review, approve it, or decline it.
4. At 48 hours, approver reminders start and repeat every 12 hours while the request remains Pending Approval or In Review.
5. If it is still undecided at 72 hours, the scheduled processor marks it Auto-approved, records a system audit event, and notifies the Founder and approvers.

`Auto-approved` means the post brief is approved for the next production step. It does not upload or publish the post to Instagram, Facebook, LinkedIn, X or YouTube.

## Timing and deployment

- Policy deadline: 72 hours after submission.
- First reminder: 48 hours after submission.
- Repeat reminder interval: 12 hours.
- Processor schedule: every 15 minutes, in `Asia/Kolkata`.
- The scheduler endpoint is `/api/cron/social-media-post-approvals` and requires `Authorization: Bearer <CRON_SECRET>`.
- Vercel Hobby schedules have a 15-minute jitter window, so automated processing may occur shortly after the exact deadline.

For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261223_social_media_post_requests.sql` once in Supabase SQL Editor before deploying. Preserve the existing `CRON_SECRET`; no new environment variable is needed.

## Notifications

The notification bell count updates while the site is open. The toast poller checks for new notifications every 45 seconds and when the tab becomes visible. Email delivery is optional and requires the existing SMTP settings.

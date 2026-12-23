# Security policy

## Supported version

Security fixes should be applied to the latest maintained OfficeFlow release. Older ZIP copies may not contain current fixes.

## Reporting a vulnerability

Do not publish credentials, personal data, exploitable URLs, or a working exploit in a public issue. For a private repository, contact the repository owner through GitHub's private reporting/contact options. Include the affected version, impact, reproduction steps, and any safe evidence needed to confirm the issue.

## Secret handling

- Never commit `.env`, database files, user uploads, backup archives, private keys, SMTP credentials, or Supabase server-side keys.
- If a secret is committed, revoke/rotate it immediately. Removing it in a later commit does not invalidate the secret or remove it from Git history.
- Keep `SECRET_KEY` stable across deployments and backups. Rotating it can invalidate sessions and make encrypted TOTP secrets, startup/company identifiers and intern bank account numbers unreadable.
- Keep the Supabase service-role/secret key on the server only. Never expose it to templates or browser JavaScript.

## Deployment expectations

- Use HTTPS for every deployed login and GPS attendance page.
- Keep the Supabase Storage bucket private and authorize downloads through the backend.
- Use a strong Admin password and enable available 2FA for privileged accounts.
- Back up the database and uploaded files, and test restoration before relying on backups.
- Restrict access to logs and backups because they may contain operational or personal information. Intern bank account numbers are encrypted at rest; full account details are available only through an Admin-only audited view.

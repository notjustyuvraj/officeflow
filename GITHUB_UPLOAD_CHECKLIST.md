# Before the first GitHub push

1. Keep the repository **Private** while the application contains organization-specific workflows and before a formal security review.
2. Confirm `.env` does not appear in `git status` or the staged diff. Only `.env.example` is allowed.
3. Confirm `instance/`, `uploads/`, `backups/`, logs, SQLite files, ZIP/archive backups, `.venv/`, `__pycache__/` and private keys are ignored.
4. Run `git status --short` and inspect every staged file before committing.
5. Search staged files for SMTP passwords, Supabase server keys, database connection strings, tokens and private keys. Do not rely only on `.gitignore`.
6. Run `python -m pip install -r requirements.txt` and `python -m unittest discover -s tests -v` locally.
7. Push to GitHub and confirm the **OfficeFlow checks** workflow passes.
8. If `.env`, a database or uploads were committed previously, `.gitignore` will not untrack them. Remove them from the Git index without deleting local data, for example `git rm --cached .env` or `git rm -r --cached instance uploads`, then commit that change.
9. If a real secret was ever committed, revoke/rotate it and clean Git history before sharing the repository. A later deletion does not make a leaked secret safe.
10. Do not add a `LICENSE` until the owner has deliberately chosen the rights under which the source may be reused.

## Suggested first commands (PowerShell)

```powershell
git init
git status --short
git add .
git status --short
# Inspect the staged file list before continuing.
git diff --cached --stat
git diff --cached --name-only
# Only after confirming no private files or secrets are staged:
git commit -m "Prepare OfficeFlow source for GitHub"
```

# Applying NFED / OfficeFlow performance patch 2.12.8

This is an overlay for the existing Flask project. It does not replace the live database or migrate records.

## Before applying

1. Back up the current project folder.
2. Keep the current Render service and Supabase project online.
3. Do not overwrite `.env`, `.git`, `instance`, `uploads`, or backup archives.

## Apply locally

1. Extract the patch ZIP into the existing project root (the folder containing `app.py`).
2. Allow the updated source files to replace matching files and allow the new files to be added.
3. Install the one added dependency:

   ```powershell
   py -3 -m pip install -r requirements.txt
   ```

4. Run local checks:

   ```powershell
   py -3 -m py_compile app.py officeflow_security.py migrate_to_cloud.py
   py -3 -m unittest discover -s tests -v
   ```

5. Test login, each user role, attendance, meetings, tasks, reports, inventory, documents and storage downloads.
6. Check the health endpoint and compare the warm dashboard load time with the earlier baseline.

## Render settings

The updated `render.yaml` declares:

- `DB_POOL_MAX_SIZE=4`
- `ENABLE_PAGE_VIEW_ANALYTICS=false`

If the Blueprint does not sync these automatically, add them under Render → Environment. Both have safe defaults in code; the API secret values and database URL must not be changed by this patch.

Page-view analytics is now opt-in. Set `ENABLE_PAGE_VIEW_ANALYTICS=true` only when the page-view chart is needed; it adds one synchronous insert to every logged-in GET request. Search analytics and audit logs are not disabled.

## Publish after tests pass

```powershell
git status
git add app.py requirements.txt render.yaml run.bat templates/base.html templates/login.html static/images/nfed-official-logo.webp tests docs README.md CHANGELOG.md VERSION.txt .env.example PERFORMANCE_PATCH_APPLY.md
git commit -m "Optimize NFED portal database round trips"
git push origin main
```

Render can deploy the pushed commit through the existing GitHub connection. Do not run `migrate_to_cloud.py`; this release is not a data migration.

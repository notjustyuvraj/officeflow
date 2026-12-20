# NFED OfficeFlow Test Fixture Fix 2.12.9

## What this fixes

The workflow test helper logged test clients in by setting only `user_id` and a CSRF token.
The application now validates `session_version` on each authenticated request. Because the
fixture omitted this value, `load_user()` correctly cleared the session and redirected most
workflow tests to `/login`, resulting in cascading failures and `None` records.

This patch updates only `tests/test_meetings.py` to read the seeded user's current
`session_version` from the test database and add it to the test session.

## Apply

Extract this ZIP at the OfficeFlow project root, allowing `tests/test_meetings.py` to be replaced.

Then run:

```powershell
py -3 -m unittest tests.test_meetings -v
py -3 -m unittest discover -s tests -v
```

This is a test-fixture-only change. It does not change production authentication, database rows,
environment variables, or application runtime code. Do not deploy this patch by itself; it only
updates the test helper.

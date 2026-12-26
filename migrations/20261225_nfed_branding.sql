-- NFED 2.12.32 branding-only content update.
-- Safe to run once on existing SQLite/PostgreSQL deployments.
-- Only system-managed help articles are updated; user-authored articles are untouched.
UPDATE knowledge_articles
SET title = REPLACE(title, 'OfficeFlow', 'NFED'),
    body = REPLACE(body, 'OfficeFlow', 'NFED')
WHERE created_by IS NULL
  AND (title LIKE '%OfficeFlow%' OR body LIKE '%OfficeFlow%');

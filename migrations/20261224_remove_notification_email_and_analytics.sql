-- OfficeFlow 2.12.29: retire optional notification email delivery and usage analytics.
-- In-app notifications remain available. SMTP remains available only for password-reset emails.
DROP TABLE IF EXISTS public.notification_email_outbox;
DROP TABLE IF EXISTS public.analytics_events;


-- Remove the retired built-in Privacy help article and make the notification guide in-app only.
DELETE FROM public.knowledge_articles
WHERE slug = 'privacy-and-data' AND created_by IS NULL;

UPDATE public.knowledge_articles
SET title = 'Notifications',
    category = 'Notifications',
    body = 'Open Notifications from the sidebar to see in-app updates. Notification reminders appear in the portal while you are signed in.'
WHERE slug = 'notifications' AND created_by IS NULL;

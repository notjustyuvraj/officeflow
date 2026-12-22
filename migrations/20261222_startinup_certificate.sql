-- NFED OfficeFlow 2.12.16: store the StartInUP registration / recognition certificate number.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
-- The number and uploaded certificate are optional until StartInUP has issued the certificate.
ALTER TABLE public.startups
  ADD COLUMN IF NOT EXISTS startinup_certificate_number TEXT NOT NULL DEFAULT '';

-- NFED OfficeFlow 2.12.12: complete startup profiles, two founders and private documents.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
ALTER TABLE public.startups
  ADD COLUMN IF NOT EXISTS registered_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS brand_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS company_email TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS company_mobile TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS dpiit_recognition_number TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS business_concept TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS innovation_type TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS innovation_model TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS funding_grants TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS website_url TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS industry_group TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS sub_sector TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS udyog_aadhaar_number TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS nature_of_entity TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS ipr_applied TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS incorporation_number TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS incorporation_date TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS registered_address TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS registered_state TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS registered_city TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS registered_tehsil TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS pincode TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS entity_pan_encrypted TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS gst_number_encrypted TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS tan_number_encrypted TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS single_founder INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS profile_completed_at TEXT DEFAULT NULL;

CREATE TABLE IF NOT EXISTS public.startup_founders (
  id BIGSERIAL PRIMARY KEY,
  startup_id BIGINT NOT NULL REFERENCES public.startups(id) ON DELETE CASCADE,
  founder_order INTEGER NOT NULL CHECK(founder_order IN (1, 2)),
  full_name TEXT NOT NULL DEFAULT '',
  gender TEXT NOT NULL DEFAULT '',
  mobile TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  pan_encrypted TEXT NOT NULL DEFAULT '',
  aadhaar_encrypted TEXT NOT NULL DEFAULT '',
  designation TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL DEFAULT '',
  equity_percent DOUBLE PRECISION,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(startup_id, founder_order)
);

CREATE TABLE IF NOT EXISTS public.startup_documents (
  id BIGSERIAL PRIMARY KEY,
  startup_id BIGINT NOT NULL REFERENCES public.startups(id) ON DELETE CASCADE,
  document_type TEXT NOT NULL,
  upload_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
  uploaded_by BIGINT REFERENCES public.users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL,
  UNIQUE(startup_id, document_type)
);

CREATE INDEX IF NOT EXISTS idx_startup_founders_startup ON public.startup_founders(startup_id, founder_order);
CREATE INDEX IF NOT EXISTS idx_startup_documents_startup ON public.startup_documents(startup_id, document_type);

-- Supabase-compatible role/function bootstrap for an isolated PostgreSQL migration rebuild.
-- These stand-ins reproduce only platform objects referenced by the migrations.
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;

CREATE OR REPLACE FUNCTION public.rls_auto_enable()
RETURNS event_trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NULL;
END;
$$;

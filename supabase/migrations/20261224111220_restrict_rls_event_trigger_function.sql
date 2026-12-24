-- The Supabase-managed ensure_rls event trigger continues to run, but its
-- SECURITY DEFINER helper is not callable through the exposed public Data API.
revoke execute on function public.rls_auto_enable() from public, anon, authenticated;

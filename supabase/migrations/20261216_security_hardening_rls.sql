-- ============================================================================
-- Migration: Security Hardening — FORCE ROW LEVEL SECURITY & Strict Isolation
-- ============================================================================
-- Enforces FORCE ROW LEVEL SECURITY across all user-data and training tables so
-- even privileged non-superuser table owners obey RLS, ensures strict
-- auth.uid() isolation policies, and keeps service_role as the sole role for
-- AES-256-GCM encrypted OAuth token tables.

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles FORCE ROW LEVEL SECURITY;

ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts FORCE ROW LEVEL SECURITY;

ALTER TABLE public.youtube_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.youtube_connections FORCE ROW LEVEL SECURITY;

ALTER TABLE public.transliteration_training_memory ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.transliteration_training_memory FORCE ROW LEVEL SECURITY;

ALTER TABLE public.daily_training_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_training_logs FORCE ROW LEVEL SECURITY;

-- Strict privilege isolation
REVOKE ALL ON public.profiles, public.posts, public.youtube_connections FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles, public.posts, public.youtube_connections TO service_role;

-- Defense-in-depth auth.uid() policies if a direct user-scoped Supabase JWT is ever evaluated
DROP POLICY IF EXISTS "Users isolate own posts via auth.uid()" ON public.posts;
CREATE POLICY "Users isolate own posts via auth.uid()"
    ON public.posts FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users isolate own youtube_connections via auth.uid()" ON public.youtube_connections;
CREATE POLICY "Users isolate own youtube_connections via auth.uid()"
    ON public.youtube_connections FOR ALL
    TO authenticated
    USING (auth.uid() = profile_id)
    WITH CHECK (auth.uid() = profile_id);

DROP POLICY IF EXISTS "Service role full access on profiles" ON public.profiles;
CREATE POLICY "Service role full access on profiles"
    ON public.profiles FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "Service role full access on posts" ON public.posts;
CREATE POLICY "Service role full access on posts"
    ON public.posts FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "Service role full access on youtube_connections" ON public.youtube_connections;
CREATE POLICY "Service role full access on youtube_connections"
    ON public.youtube_connections FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

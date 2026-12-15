-- ============================================================================
-- Migration: Add YouTube Shorts OAuth Connections & Dual-Platform Post Fields
-- ============================================================================
-- Stores per-channel Google/YouTube OAuth credentials strictly server-side
-- (`service_role` only). Zero tokens are ever exposed to anon/authenticated
-- Supabase client roles or frontend JavaScript.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE IF NOT EXISTS public.youtube_connections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    yt_channel_id TEXT UNIQUE NOT NULL,
    channel_title TEXT NOT NULL DEFAULT '',
    thumbnail_url TEXT NOT NULL DEFAULT '',
    access_token TEXT NOT NULL DEFAULT '',
    refresh_token TEXT NOT NULL DEFAULT '',
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_youtube_connections_profile ON public.youtube_connections(profile_id);
CREATE INDEX IF NOT EXISTS idx_youtube_connections_channel ON public.youtube_connections(yt_channel_id);

DROP TRIGGER IF EXISTS trg_youtube_connections_updated_at ON public.youtube_connections;
CREATE TRIGGER trg_youtube_connections_updated_at
    BEFORE UPDATE ON public.youtube_connections
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

ALTER TABLE public.youtube_connections ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Service role full access on youtube_connections" ON public.youtube_connections;
CREATE POLICY "Service role full access on youtube_connections"
    ON public.youtube_connections FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

REVOKE ALL ON public.youtube_connections FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.youtube_connections TO service_role;

-- ============================================================================
-- Mehfil Voice Studio - 100% Free Instagram Creator Schema (RLS + Fair-Use RPC)
-- ============================================================================
-- Run this script once in your Supabase SQL Editor (Dashboard -> SQL Editor).

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Free Instagram Creator Profiles & Server-Side Tokens + Fair-Use Counters
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ig_user_id TEXT UNIQUE NOT NULL,
    ig_username TEXT NOT NULL,
    email TEXT,
    full_name TEXT,
    avatar_url TEXT,
    account_type TEXT,
    access_token TEXT,
    token_expires_at TIMESTAMPTZ,
    fb_page_id TEXT DEFAULT '',
    fb_page_name TEXT DEFAULT '',
    fb_page_access_token TEXT DEFAULT '',
    fb_connected_at TIMESTAMPTZ,
    last_login_at TIMESTAMPTZ DEFAULT NOW(),
    daily_tts_count INTEGER NOT NULL DEFAULT 0 CHECK (daily_tts_count >= 0),
    daily_render_count INTEGER NOT NULL DEFAULT 0 CHECK (daily_render_count >= 0),
    daily_usage_reset_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Rendered Cards / Reels & Published Instagram Posts
CREATE TABLE IF NOT EXISTS public.posts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    script_text TEXT NOT NULL,
    caption TEXT NOT NULL DEFAULT '',
    hashtags TEXT NOT NULL DEFAULT '',
    media_type TEXT NOT NULL CHECK (media_type IN ('CARD', 'REELS', 'CAROUSEL')),
    media_url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'scheduled', 'processing', 'published', 'failed')),
    ig_media_id TEXT,
    permalink TEXT,
    bucket TEXT DEFAULT '',
    challenge_meta JSONB DEFAULT '{}'::jsonb,
    scheduled_for TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_profiles_ig_user_id ON public.profiles(ig_user_id);
CREATE INDEX IF NOT EXISTS idx_posts_user_created ON public.posts(user_id, created_at DESC);

-- Auto-update updated_at timestamp
CREATE OR REPLACE FUNCTION public.touch_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_profiles_updated_at ON public.profiles;
CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- Atomic 24-Hour Fair-Use Quota RPC (prevents race conditions on concurrent requests)
CREATE OR REPLACE FUNCTION public.consume_daily_quota(
    p_profile_uuid UUID,
    p_kind TEXT DEFAULT 'tts',
    p_limit INTEGER DEFAULT 50
)
RETURNS TABLE (
    allowed BOOLEAN,
    daily_tts_count INTEGER,
    daily_render_count INTEGER,
    daily_usage_reset_at TIMESTAMPTZ,
    message TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_tts INTEGER := 0;
    v_ren INTEGER := 0;
    v_reset TIMESTAMPTZ := NOW();
    v_current INTEGER := 0;
BEGIN
    SELECT p.daily_tts_count, p.daily_render_count, p.daily_usage_reset_at
      INTO v_tts, v_ren, v_reset
      FROM public.profiles p
     WHERE p.id = p_profile_uuid
     FOR UPDATE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT FALSE, 0, 0, NOW(), 'Creator profile not found'::TEXT;
        RETURN;
    END IF;

    IF v_reset IS NULL OR (NOW() - v_reset) >= INTERVAL '24 hours' THEN
        v_tts := 0;
        v_ren := 0;
        v_reset := NOW();
    END IF;

    v_current := CASE WHEN LOWER(COALESCE(p_kind, 'tts')) = 'render' THEN v_ren ELSE v_tts END;

    IF v_current >= COALESCE(p_limit, 50) THEN
        UPDATE public.profiles
           SET daily_tts_count = v_tts,
               daily_render_count = v_ren,
               daily_usage_reset_at = v_reset
         WHERE id = p_profile_uuid;
        RETURN QUERY SELECT FALSE, v_tts, v_ren, v_reset, 'Daily fair-use limit reached'::TEXT;
        RETURN;
    END IF;

    IF LOWER(COALESCE(p_kind, 'tts')) = 'render' THEN
        v_ren := v_ren + 1;
    ELSE
        v_tts := v_tts + 1;
    END IF;

    UPDATE public.profiles
       SET daily_tts_count = v_tts,
           daily_render_count = v_ren,
           daily_usage_reset_at = v_reset,
           updated_at = NOW()
     WHERE id = p_profile_uuid;

    RETURN QUERY SELECT TRUE, v_tts, v_ren, v_reset, 'OK'::TEXT;
END;
$$;

-- Strict Row Level Security: protect encrypted OAuth tokens exclusively inside backend `service_role`
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles FORCE ROW LEVEL SECURITY;
ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts FORCE ROW LEVEL SECURITY;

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

REVOKE ALL ON FUNCTION public.consume_daily_quota(UUID, TEXT, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.consume_daily_quota(UUID, TEXT, INTEGER) TO service_role;

REVOKE ALL ON public.profiles, public.posts FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles, public.posts TO service_role;

-- 3. Real-Time Contextual Transliteration Training Memory (Shared Self-Training Cache)
CREATE TABLE IF NOT EXISTS public.transliteration_training_memory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hinglish_source TEXT NOT NULL,
    normalized_hinglish TEXT NOT NULL,
    left_context JSONB NOT NULL DEFAULT '[]'::jsonb,
    right_context JSONB NOT NULL DEFAULT '[]'::jsonb,
    rejected_output TEXT NOT NULL DEFAULT '',
    accepted_hindi TEXT NOT NULL,
    accepted_urdu TEXT NOT NULL DEFAULT '',
    frequency INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'user_verified',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.daily_training_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_date DATE NOT NULL,
    learned_count INTEGER NOT NULL DEFAULT 0,
    pending_count INTEGER NOT NULL DEFAULT 0,
    benchmark_accuracy NUMERIC(6, 4) NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'promoted',
    summary TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_training_memory_norm ON public.transliteration_training_memory(normalized_hinglish, frequency DESC);
CREATE INDEX IF NOT EXISTS idx_daily_training_logs_date ON public.daily_training_logs(run_date DESC, created_at DESC);

DROP TRIGGER IF EXISTS trg_training_memory_updated_at ON public.transliteration_training_memory;
CREATE TRIGGER trg_training_memory_updated_at
    BEFORE UPDATE ON public.transliteration_training_memory
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

ALTER TABLE public.transliteration_training_memory ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.transliteration_training_memory FORCE ROW LEVEL SECURITY;
ALTER TABLE public.daily_training_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_training_logs FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Authenticated users read training memory" ON public.transliteration_training_memory;
CREATE POLICY "Authenticated users read training memory"
    ON public.transliteration_training_memory FOR SELECT
    TO authenticated
    USING (true);

DROP POLICY IF EXISTS "Authenticated users read training logs" ON public.daily_training_logs;
CREATE POLICY "Authenticated users read training logs"
    ON public.daily_training_logs FOR SELECT
    TO authenticated
    USING (true);

REVOKE ALL ON public.transliteration_training_memory, public.daily_training_logs FROM PUBLIC, anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.transliteration_training_memory, public.daily_training_logs TO service_role;
GRANT SELECT ON public.transliteration_training_memory, public.daily_training_logs TO authenticated;

-- 4. Server-Side YouTube OAuth Connections (Zero Client Token Exposure)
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
ALTER TABLE public.youtube_connections FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Service role full access on youtube_connections" ON public.youtube_connections;
CREATE POLICY "Service role full access on youtube_connections"
    ON public.youtube_connections FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

REVOKE ALL ON public.youtube_connections FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.youtube_connections TO service_role;

-- 5. Saved Growth Scripts (Content Buckets + Follower Challenge Metadata)
CREATE TABLE IF NOT EXISTS public.saved_scripts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    script_text TEXT NOT NULL DEFAULT '',
    bucket TEXT NOT NULL DEFAULT 'raat_ke_alfaaz',
    follower_handle TEXT NOT NULL DEFAULT '',
    challenge_word TEXT NOT NULL DEFAULT '',
    audio_url TEXT NOT NULL DEFAULT '',
    voice_id TEXT NOT NULL DEFAULT '',
    emotion TEXT NOT NULL DEFAULT '',
    soundscape_id TEXT NOT NULL DEFAULT '',
    duration_sec REAL NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_scripts_user_bucket_updated
    ON public.saved_scripts(user_id, bucket, updated_at DESC);

DROP TRIGGER IF EXISTS trg_saved_scripts_updated_at ON public.saved_scripts;
CREATE TRIGGER trg_saved_scripts_updated_at
    BEFORE UPDATE ON public.saved_scripts
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

ALTER TABLE public.saved_scripts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.saved_scripts FORCE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.saved_scripts FROM PUBLIC, anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.saved_scripts TO authenticated, service_role;

DROP POLICY IF EXISTS "saved_scripts_select_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_select_own"
    ON public.saved_scripts FOR SELECT TO authenticated
    USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "saved_scripts_insert_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_insert_own"
    ON public.saved_scripts FOR INSERT TO authenticated
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "saved_scripts_update_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_update_own"
    ON public.saved_scripts FOR UPDATE TO authenticated
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "saved_scripts_delete_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_delete_own"
    ON public.saved_scripts FOR DELETE TO authenticated
    USING (auth.uid() = user_id);

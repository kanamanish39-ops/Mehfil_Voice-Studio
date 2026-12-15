-- ============================================================================
-- Migration: Convert Mehfil Voice Studio to 100% Free Access + Instagram Login
-- ============================================================================
-- Run cleanly on an existing Supabase Postgres database to remove unused
-- Razorpay/Dodo transactions & credit paywalls while preserving `posts` and
-- `transliteration_training_memory` records.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Drop legacy credit/billing triggers, functions & transactions table
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
DROP FUNCTION IF EXISTS public.handle_new_user();
DROP FUNCTION IF EXISTS public.deduct_credit(UUID, INTEGER);
DROP FUNCTION IF EXISTS public.apply_payment_credit(UUID, TEXT, TEXT, NUMERIC, TEXT, INTEGER, TEXT, JSONB);
DROP TABLE IF EXISTS public.transactions CASCADE;

-- 2. Re-center `public.profiles` on Instagram Login & Fair-Use Quotas
ALTER TABLE public.profiles
    DROP CONSTRAINT IF EXISTS profiles_id_fkey;

ALTER TABLE public.profiles
    ALTER COLUMN id SET DEFAULT gen_random_uuid();

ALTER TABLE public.profiles
    DROP COLUMN IF EXISTS plan,
    DROP COLUMN IF EXISTS credits,
    DROP COLUMN IF EXISTS pro_expires_at;

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS ig_user_id TEXT,
    ADD COLUMN IF NOT EXISTS ig_username TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS full_name TEXT,
    ADD COLUMN IF NOT EXISTS avatar_url TEXT,
    ADD COLUMN IF NOT EXISTS account_type TEXT,
    ADD COLUMN IF NOT EXISTS access_token TEXT,
    ADD COLUMN IF NOT EXISTS token_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS daily_tts_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS daily_render_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS daily_usage_reset_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- Assign deterministic legacy placeholder IDs only if legacy rows exist without ig_user_id,
-- then enforce UNIQUE + NOT NULL cleanly.
UPDATE public.profiles
   SET ig_user_id = 'legacy_' || REPLACE(id::TEXT, '-', ''),
       ig_username = COALESCE(NULLIF(ig_username, ''), SPLIT_PART(COALESCE(email, id::TEXT), '@', 1))
 WHERE ig_user_id IS NULL OR ig_user_id = '';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM pg_constraint
         WHERE conrelid = 'public.profiles'::regclass
           AND conname = 'profiles_ig_user_id_key'
    ) THEN
        ALTER TABLE public.profiles ADD CONSTRAINT profiles_ig_user_id_key UNIQUE (ig_user_id);
    END IF;
END $$;

ALTER TABLE public.profiles
    ALTER COLUMN ig_user_id SET NOT NULL,
    ALTER COLUMN ig_username SET NOT NULL;

CREATE INDEX IF NOT EXISTS idx_profiles_ig_user_id ON public.profiles(ig_user_id);

-- 3. Migrate `social_accounts` tokens if present, then retire legacy social_accounts table
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'social_accounts') THEN
        UPDATE public.profiles p
           SET ig_username = COALESCE(NULLIF(sa.ig_username, ''), p.ig_username),
               access_token = COALESCE(NULLIF(p.access_token, ''), sa.access_token),
               token_expires_at = COALESCE(p.token_expires_at, sa.token_expires_at)
          FROM public.social_accounts sa
         WHERE sa.user_id = p.id
           AND sa.platform = 'instagram'
           AND sa.access_token IS NOT NULL;
    END IF;
END $$;

DROP TABLE IF EXISTS public.social_accounts CASCADE;

-- 4. Atomic 24-Hour Fair-Use Quota RPC (prevents race conditions on concurrent requests)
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

-- 5. Strict RLS & Privileges: only `service_role` backend ever reads/writes `profiles.access_token`
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view own profile" ON public.profiles;
DROP POLICY IF EXISTS "Users can update own profile name" ON public.profiles;
DROP POLICY IF EXISTS "Service role full access on profiles" ON public.profiles;
CREATE POLICY "Service role full access on profiles"
    ON public.profiles FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "Users manage own posts" ON public.posts;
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

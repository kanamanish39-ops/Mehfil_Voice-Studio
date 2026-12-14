-- ============================================================================
-- Mehfil Voice Studio - Multi-User SaaS Supabase Postgres Schema (RLS + RPC)
-- ============================================================================
-- Run this script once in your Supabase SQL Editor (Dashboard -> SQL Editor).

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. User Profiles & Credit Wallet
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT,
    full_name TEXT,
    plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro')),
    credits INTEGER NOT NULL DEFAULT 5 CHECK (credits >= 0),
    pro_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Connected Social Accounts (Meta Instagram Business + Facebook Page)
CREATE TABLE IF NOT EXISTS public.social_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    platform TEXT NOT NULL CHECK (platform IN ('instagram', 'facebook')),
    ig_user_id TEXT,
    ig_username TEXT,
    fb_page_id TEXT,
    access_token TEXT NOT NULL,
    token_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, platform)
);

-- 3. Rendered Cards / Reels & Published Social Posts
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
    scheduled_for TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Payment & Credit Ledger (Idempotent by gateway_payment_id)
CREATE TABLE IF NOT EXISTS public.transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    gateway TEXT NOT NULL CHECK (gateway IN ('razorpay', 'dodo', 'system')),
    gateway_payment_id TEXT NOT NULL UNIQUE,
    amount_paid NUMERIC(12, 2) NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'INR',
    credits_added INTEGER NOT NULL DEFAULT 0,
    plan_granted TEXT CHECK (plan_granted IS NULL OR plan_granted IN ('free', 'pro')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed', 'refunded')),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Helpful Indexes
CREATE INDEX IF NOT EXISTS idx_social_accounts_user ON public.social_accounts(user_id);
CREATE INDEX IF NOT EXISTS idx_posts_user_created ON public.posts(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_transactions_user_created ON public.transactions(user_id, created_at DESC);

-- Auto-update updated_at timestamps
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

DROP TRIGGER IF EXISTS trg_social_accounts_updated_at ON public.social_accounts;
CREATE TRIGGER trg_social_accounts_updated_at
    BEFORE UPDATE ON public.social_accounts
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- Grant 5 Free Starter Credits on Every New Signup
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.profiles (id, email, full_name, plan, credits)
    VALUES (
        NEW.id,
        NEW.email,
        COALESCE(NEW.raw_user_meta_data ->> 'full_name', NEW.raw_user_meta_data ->> 'name', ''),
        'free',
        5
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- Atomic Credit Deduction RPC (prevents negative balances)
CREATE OR REPLACE FUNCTION public.deduct_credit(user_uuid UUID, amount INTEGER DEFAULT 1)
RETURNS TABLE (
    success BOOLEAN,
    remaining_credits INTEGER,
    plan TEXT,
    message TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_plan TEXT;
    v_credits INTEGER;
    v_pro_expires TIMESTAMPTZ;
BEGIN
    IF amount IS NULL OR amount <= 0 THEN
        RETURN QUERY SELECT FALSE, 0, 'free'::TEXT, 'Amount must be positive'::TEXT;
        RETURN;
    END IF;

    SELECT p.plan, p.credits, p.pro_expires_at
      INTO v_plan, v_credits, v_pro_expires
      FROM public.profiles p
     WHERE p.id = user_uuid
     FOR UPDATE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT FALSE, 0, 'free'::TEXT, 'Profile not found'::TEXT;
        RETURN;
    END IF;

    -- Active Creator Pro subscribers bypass credit depletion
    IF v_plan = 'pro' AND (v_pro_expires IS NULL OR v_pro_expires > NOW()) THEN
        RETURN QUERY SELECT TRUE, v_credits, v_plan, 'Pro plan active (0 credits deducted)'::TEXT;
        RETURN;
    END IF;

    UPDATE public.profiles
       SET credits = credits - amount,
           updated_at = NOW()
     WHERE id = user_uuid
       AND credits >= amount
     RETURNING profiles.credits, profiles.plan
      INTO v_credits, v_plan;

    IF NOT FOUND THEN
        RETURN QUERY SELECT FALSE, COALESCE(v_credits, 0), COALESCE(v_plan, 'free'), 'Insufficient credits'::TEXT;
        RETURN;
    END IF;

    RETURN QUERY SELECT TRUE, v_credits, v_plan, 'Credit deducted successfully'::TEXT;
END;
$$;

-- Atomic Idempotent Payment Credit RPC
CREATE OR REPLACE FUNCTION public.apply_payment_credit(
    p_user_uuid UUID,
    p_gateway TEXT,
    p_gateway_payment_id TEXT,
    p_amount_paid NUMERIC,
    p_currency TEXT,
    p_credits_added INTEGER,
    p_plan_granted TEXT DEFAULT NULL,
    p_metadata JSONB DEFAULT '{}'::jsonb
)
RETURNS TABLE (
    applied BOOLEAN,
    already_processed BOOLEAN,
    new_credits INTEGER,
    new_plan TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_existing UUID;
    v_credits INTEGER;
    v_plan TEXT;
BEGIN
    SELECT id INTO v_existing
      FROM public.transactions
     WHERE gateway_payment_id = p_gateway_payment_id;

    IF FOUND THEN
        SELECT credits, plan INTO v_credits, v_plan
          FROM public.profiles
         WHERE id = p_user_uuid;
        RETURN QUERY SELECT FALSE, TRUE, COALESCE(v_credits, 0), COALESCE(v_plan, 'free');
        RETURN;
    END IF;

    INSERT INTO public.transactions (
        user_id, gateway, gateway_payment_id, amount_paid, currency,
        credits_added, plan_granted, status, metadata
    ) VALUES (
        p_user_uuid, p_gateway, p_gateway_payment_id, p_amount_paid, p_currency,
        GREATEST(COALESCE(p_credits_added, 0), 0), p_plan_granted, 'completed', COALESCE(p_metadata, '{}'::jsonb)
    );

    UPDATE public.profiles
       SET credits = credits + GREATEST(COALESCE(p_credits_added, 0), 0),
           plan = CASE WHEN p_plan_granted = 'pro' THEN 'pro' ELSE profiles.plan END,
           pro_expires_at = CASE
               WHEN p_plan_granted = 'pro' THEN GREATEST(COALESCE(profiles.pro_expires_at, NOW()), NOW()) + INTERVAL '30 days'
               ELSE profiles.pro_expires_at
           END,
           updated_at = NOW()
     WHERE id = p_user_uuid
     RETURNING profiles.credits, profiles.plan INTO v_credits, v_plan;

    RETURN QUERY SELECT TRUE, FALSE, COALESCE(v_credits, 0), COALESCE(v_plan, 'free');
END;
$$;

-- ============================================================================
-- Row Level Security (RLS)
-- ============================================================================
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.social_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.transactions ENABLE ROW LEVEL SECURITY;

-- Profiles policies
DROP POLICY IF EXISTS "Users can view own profile" ON public.profiles;
CREATE POLICY "Users can view own profile"
    ON public.profiles FOR SELECT
    USING ((SELECT auth.uid()) = id);

DROP POLICY IF EXISTS "Users can update own profile name" ON public.profiles;
CREATE POLICY "Users can update own profile name"
    ON public.profiles FOR UPDATE
    USING ((SELECT auth.uid()) = id)
    WITH CHECK ((SELECT auth.uid()) = id);

-- Social Accounts policies
DROP POLICY IF EXISTS "Users manage own social accounts" ON public.social_accounts;
CREATE POLICY "Users manage own social accounts"
    ON public.social_accounts FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- Posts policies
DROP POLICY IF EXISTS "Users manage own posts" ON public.posts;
CREATE POLICY "Users manage own posts"
    ON public.posts FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- Transactions policies (read-only for users; written by backend service role / RPC)
DROP POLICY IF EXISTS "Users view own transactions" ON public.transactions;
CREATE POLICY "Users view own transactions"
    ON public.transactions FOR SELECT
    USING ((SELECT auth.uid()) = user_id);

-- Lock down SECURITY DEFINER functions so only backend service_role can call credit/billing RPCs
REVOKE ALL ON FUNCTION public.handle_new_user() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.deduct_credit(UUID, INTEGER) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.apply_payment_credit(UUID, TEXT, TEXT, NUMERIC, TEXT, INTEGER, TEXT, JSONB) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.deduct_credit(UUID, INTEGER) TO service_role;
GRANT EXECUTE ON FUNCTION public.apply_payment_credit(UUID, TEXT, TEXT, NUMERIC, TEXT, INTEGER, TEXT, JSONB) TO service_role;

-- Explicit table grants so PostgREST (service_role + RLS-enforced authenticated) can access tables
REVOKE ALL ON public.profiles, public.social_accounts, public.posts, public.transactions FROM PUBLIC, anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles, public.social_accounts, public.posts, public.transactions TO service_role;
GRANT SELECT, UPDATE ON public.profiles TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.social_accounts TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.posts TO authenticated;
GRANT SELECT ON public.transactions TO authenticated;

-- 5. Real-Time Contextual Transliteration Training Memory (Shared Self-Training Cache)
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
ALTER TABLE public.daily_training_logs ENABLE ROW LEVEL SECURITY;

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

-- Migration: Multi-Platform Shayari Growth Engine
-- Adds saved_scripts (bucket + challenge metadata), posts bucket/challenge_meta columns,
-- and encrypted Facebook Page linkage fields on profiles (preserving strict RLS).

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

ALTER TABLE public.saved_scripts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.saved_scripts FORCE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.saved_scripts FROM anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.saved_scripts TO authenticated, service_role;

DROP POLICY IF EXISTS "saved_scripts_select_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_select_own" ON public.saved_scripts
  FOR SELECT TO authenticated USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "saved_scripts_insert_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_insert_own" ON public.saved_scripts
  FOR INSERT TO authenticated WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "saved_scripts_update_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_update_own" ON public.saved_scripts
  FOR UPDATE TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "saved_scripts_delete_own" ON public.saved_scripts;
CREATE POLICY "saved_scripts_delete_own" ON public.saved_scripts
  FOR DELETE TO authenticated USING (auth.uid() = user_id);

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_proc WHERE proname = 'touch_updated_at'
  ) THEN
    DROP TRIGGER IF EXISTS trg_saved_scripts_updated_at ON public.saved_scripts;
    CREATE TRIGGER trg_saved_scripts_updated_at
      BEFORE UPDATE ON public.saved_scripts
      FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();
  END IF;
END $$;

ALTER TABLE public.posts
  ADD COLUMN IF NOT EXISTS bucket TEXT DEFAULT '';

ALTER TABLE public.posts
  ADD COLUMN IF NOT EXISTS challenge_meta JSONB DEFAULT '{}'::jsonb;

ALTER TABLE public.profiles
  ADD COLUMN IF NOT EXISTS fb_page_id TEXT DEFAULT '';

ALTER TABLE public.profiles
  ADD COLUMN IF NOT EXISTS fb_page_name TEXT DEFAULT '';

ALTER TABLE public.profiles
  ADD COLUMN IF NOT EXISTS fb_page_access_token TEXT DEFAULT '';

ALTER TABLE public.profiles
  ADD COLUMN IF NOT EXISTS fb_connected_at TIMESTAMPTZ;

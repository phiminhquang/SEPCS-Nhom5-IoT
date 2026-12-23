-- ============================================================================
-- SEPCS — PHÂN QUYỀN 3 CẤP SUPABASE AUTH (GUEST < USER < ADMIN)
--   - Guest : Khách vãng lai không cần đăng nhập (xem Giới thiệu/Bãi đỗ/Bản đồ, theo dõi trạng thái)
--   - User  : Tài khoản đăng ký/đăng nhập (role = 'user') -> bật nhận email cảnh báo sự cố
--   - Admin : Tài khoản được cấp role = 'admin' -> mở toàn bộ 7 trang & điều khiển phần cứng
-- Cách dùng: Mở Supabase Dashboard -> SQL Editor -> New query -> Dán & bấm RUN
-- ============================================================================

-- 1. Tạo bảng lưu hồ sơ, vai trò và cấu hình thông báo gắn với auth.users
CREATE TABLE IF NOT EXISTS public.user_profiles (
  id           UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
  username     TEXT NOT NULL DEFAULT '',
  email        TEXT NOT NULL,
  full_name    TEXT NOT NULL DEFAULT '',
  role         TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
  notify_email BOOLEAN NOT NULL DEFAULT FALSE,
  alert_email  TEXT NOT NULL DEFAULT '',
  watched_slot TEXT NOT NULL DEFAULT 'ALL' CHECK (watched_slot IN ('ALL', 'A01', 'A02', 'A03', 'A04')),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Nâng cấp an toàn nếu trước đó bạn đã chạy bản SQL cũ
ALTER TABLE public.user_profiles
  ADD COLUMN IF NOT EXISTS username TEXT NOT NULL DEFAULT '';

ALTER TABLE public.user_profiles
  ADD COLUMN IF NOT EXISTS notify_email BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.user_profiles
  ADD COLUMN IF NOT EXISTS alert_email TEXT NOT NULL DEFAULT '';

ALTER TABLE public.user_profiles
  ADD COLUMN IF NOT EXISTS watched_slot TEXT NOT NULL DEFAULT 'ALL';

-- Tự điền cột username từ phần trước dấu @ cho các tài khoản đã có
UPDATE public.user_profiles
SET username = LOWER(SPLIT_PART(email, '@', 1))
WHERE username = '' AND email <> '';

CREATE INDEX IF NOT EXISTS idx_user_profiles_username ON public.user_profiles (username);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'user_profiles_watched_slot_check'
  ) THEN
    ALTER TABLE public.user_profiles
      ADD CONSTRAINT user_profiles_watched_slot_check
      CHECK (watched_slot IN ('ALL', 'A01', 'A02', 'A03', 'A04'));
  END IF;
END $$;

GRANT USAGE ON SCHEMA public TO authenticated;
REVOKE UPDATE ON public.user_profiles FROM authenticated;
GRANT SELECT, UPDATE (full_name, notify_email, alert_email, watched_slot) ON public.user_profiles TO authenticated;

CREATE OR REPLACE FUNCTION public.is_sepcs_admin()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
  SELECT EXISTS (
    SELECT 1 FROM public.user_profiles
    WHERE id = auth.uid() AND role = 'admin'
  );
$$;
GRANT EXECUTE ON FUNCTION public.is_sepcs_admin() TO authenticated;

ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;

-- Người dùng đã đăng nhập đọc hồ sơ của chính mình; Admin đọc được hồ sơ để hỗ trợ/giám sát
DROP POLICY IF EXISTS "Users read own profile" ON public.user_profiles;
CREATE POLICY "Users read own profile"
  ON public.user_profiles FOR SELECT TO authenticated
  USING (auth.uid() = id OR public.is_sepcs_admin());

-- Người dùng chỉ được sửa họ tên & cấu hình nhận email của chính mình (KHÔNG thể tự đổi role!)
DROP POLICY IF EXISTS "Users update own name" ON public.user_profiles;
DROP POLICY IF EXISTS "Users update own profile" ON public.user_profiles;
CREATE POLICY "Users update own profile"
  ON public.user_profiles FOR UPDATE TO authenticated
  USING (auth.uid() = id)
  WITH CHECK (auth.uid() = id);

-- 2. Trigger tự động tạo hồ sơ role = 'user' mỗi khi có tài khoản mới đăng ký
CREATE OR REPLACE FUNCTION public.handle_new_sepcs_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_user TEXT;
BEGIN
  v_user := LOWER(COALESCE(NULLIF(NEW.raw_user_meta_data ->> 'username', ''), SPLIT_PART(COALESCE(NEW.email, ''), '@', 1)));
  INSERT INTO public.user_profiles (id, username, email, full_name, role, notify_email, alert_email, watched_slot)
  VALUES (
    NEW.id,
    v_user,
    COALESCE(NEW.email, ''),
    COALESCE(NEW.raw_user_meta_data ->> 'full_name', v_user),
    'user',
    LOWER(COALESCE(NEW.raw_user_meta_data ->> 'notify_email', '')) IN ('true', '1', 'yes'),
    COALESCE(NEW.raw_user_meta_data ->> 'alert_email', ''),
    CASE
      WHEN COALESCE(NEW.raw_user_meta_data ->> 'watched_slot', 'ALL') IN ('ALL', 'A01', 'A02', 'A03', 'A04')
        THEN COALESCE(NEW.raw_user_meta_data ->> 'watched_slot', 'ALL')
      ELSE 'ALL'
    END
  )
  ON CONFLICT (id) DO NOTHING;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created_sepcs ON auth.users;
CREATE TRIGGER on_auth_user_created_sepcs
  AFTER INSERT ON auth.users
  FOR EACH ROW EXECUTE FUNCTION public.handle_new_sepcs_user();

-- 3. Đồng bộ lại nếu trước đó đã tạo sẵn tài khoản trong Authentication -> Users
INSERT INTO public.user_profiles (id, username, email, full_name, role, notify_email, alert_email, watched_slot)
SELECT
  id,
  LOWER(COALESCE(NULLIF(raw_user_meta_data ->> 'username', ''), SPLIT_PART(COALESCE(email, ''), '@', 1))),
  COALESCE(email, ''),
  COALESCE(raw_user_meta_data ->> 'full_name', LOWER(SPLIT_PART(COALESCE(email, ''), '@', 1))),
  'user',
  FALSE,
  '',
  'ALL'
FROM auth.users
ON CONFLICT (id) DO NOTHING;

-- 4. Bảng lịch sử sạc riêng của từng User (bảo vệ bằng RLS: mỗi tài khoản chỉ thấy & ghi lịch sử của chính mình)
CREATE TABLE IF NOT EXISTS public.user_charging_history (
  id           BIGSERIAL PRIMARY KEY,
  user_id      UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  user_email   TEXT NOT NULL DEFAULT '',
  lot_id       TEXT NOT NULL DEFAULT 'lot1',
  slot_id      TEXT NOT NULL CHECK (slot_id IN ('A01', 'A02', 'A03', 'A04')),
  started_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ended_at     TIMESTAMPTZ,
  start_soc    INT NOT NULL DEFAULT 0,
  end_soc      INT NOT NULL DEFAULT 0,
  target_soc   INT NOT NULL DEFAULT 100,
  energy_kwh   NUMERIC(8,3) NOT NULL DEFAULT 0,
  duration_sec INT NOT NULL DEFAULT 0,
  status       TEXT NOT NULL DEFAULT 'CHARGING' CHECK (status IN ('CHARGING', 'COMPLETED', 'STOPPED', 'FAULT')),
  stop_reason  TEXT,
  max_temp_c   NUMERIC(5,2),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_charging_history_user_time
  ON public.user_charging_history (user_id, started_at DESC);

GRANT SELECT, INSERT, UPDATE ON public.user_charging_history TO authenticated;
GRANT USAGE, SELECT ON SEQUENCE public.user_charging_history_id_seq TO authenticated;



ALTER TABLE public.user_charging_history ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users read own charging history" ON public.user_charging_history;
DROP POLICY IF EXISTS "Users read own or admin reads all charging history" ON public.user_charging_history;
CREATE POLICY "Users read own or admin reads all charging history"
  ON public.user_charging_history FOR SELECT TO authenticated
  USING (auth.uid() = user_id OR public.is_sepcs_admin());

DROP POLICY IF EXISTS "Users insert own charging history" ON public.user_charging_history;
CREATE POLICY "Users insert own charging history"
  ON public.user_charging_history FOR INSERT TO authenticated
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users update own charging history" ON public.user_charging_history;
CREATE POLICY "Users update own charging history"
  ON public.user_charging_history FOR UPDATE TO authenticated
  USING (auth.uid() = user_id)
  WITH CHECK (auth.uid() = user_id);

-- ============================================================================
-- 5. CẤP QUYỀN ADMIN CHỈ CẦN TÊN ĐĂNG NHẬP 'admin' (KHÔNG CẦN MAIL!):
--    Cách làm: Đăng ký tài khoản tên 'admin' ngay trên Web -> chạy 1 dòng dưới:
-- ============================================================================
-- UPDATE public.user_profiles SET role = 'admin', full_name = 'Admin SEPCS' WHERE username = 'admin';

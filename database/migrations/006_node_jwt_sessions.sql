BEGIN;
CREATE TABLE IF NOT EXISTS public.sepcs_jwt_sessions(
 id uuid PRIMARY KEY,user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 refresh_hash text NOT NULL CHECK(refresh_hash ~ '^[0-9a-f]{64}$'),
 created_at timestamptz NOT NULL DEFAULT now(),last_used_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,revoked_at timestamptz
);
CREATE INDEX IF NOT EXISTS sepcs_jwt_sessions_user ON public.sepcs_jwt_sessions(user_id,expires_at);
ALTER TABLE public.sepcs_jwt_sessions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sepcs_jwt_sessions FROM anon,authenticated;
GRANT SELECT ON public.sepcs_jwt_sessions TO authenticated;
DROP POLICY IF EXISTS sepcs_own_jwt_sessions ON public.sepcs_jwt_sessions;
CREATE POLICY sepcs_own_jwt_sessions ON public.sepcs_jwt_sessions FOR SELECT TO authenticated USING(user_id=auth.uid());
CREATE OR REPLACE FUNCTION public.sepcs_create_jwt_session(p_id uuid,p_hash text,p_expires timestamptz)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
 IF auth.uid() IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
 IF p_id IS NULL OR p_hash IS NULL OR p_hash !~ '^[0-9a-f]{64}$' OR p_expires IS NULL OR p_expires<=now() OR p_expires>now()+interval '31 days'
 THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
 INSERT INTO public.sepcs_jwt_sessions(id,user_id,refresh_hash,expires_at)VALUES(p_id,auth.uid(),p_hash,p_expires);
END;
$$;
CREATE OR REPLACE FUNCTION public.sepcs_rotate_jwt_session(p_id uuid,p_old_hash text,p_new_hash text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE current_row public.sepcs_jwt_sessions%ROWTYPE;
BEGIN
 IF auth.uid() IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
 IF p_old_hash IS NULL OR p_old_hash !~ '^[0-9a-f]{64}$' OR p_new_hash IS NULL OR p_new_hash !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
 SELECT * INTO current_row FROM public.sepcs_jwt_sessions WHERE id=p_id AND user_id=auth.uid() FOR UPDATE;
 IF NOT FOUND OR current_row.revoked_at IS NOT NULL OR current_row.expires_at<=now() THEN RETURN FALSE; END IF;
 IF current_row.refresh_hash<>p_old_hash THEN
  UPDATE public.sepcs_jwt_sessions SET revoked_at=now() WHERE id=p_id;
  RETURN FALSE;
 END IF;
 UPDATE public.sepcs_jwt_sessions SET refresh_hash=p_new_hash,last_used_at=now() WHERE id=p_id;
 RETURN TRUE;
END;
$$;
CREATE OR REPLACE FUNCTION public.sepcs_revoke_jwt_session(p_id uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
 IF auth.uid() IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
 UPDATE public.sepcs_jwt_sessions SET revoked_at=coalesce(revoked_at,now()) WHERE id=p_id AND user_id=auth.uid();
END;
$$;
REVOKE ALL ON FUNCTION public.sepcs_create_jwt_session(uuid,text,timestamptz),public.sepcs_rotate_jwt_session(uuid,text,text),public.sepcs_revoke_jwt_session(uuid) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_create_jwt_session(uuid,text,timestamptz),public.sepcs_rotate_jwt_session(uuid,text,text),public.sepcs_revoke_jwt_session(uuid) TO authenticated;
NOTIFY pgrst,'reload schema';
COMMIT;

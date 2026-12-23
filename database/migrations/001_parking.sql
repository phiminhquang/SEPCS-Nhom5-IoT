-- Additive migration. Existing telemetry_logs and charging_sessions are untouched.
-- Run once through Supabase SQL Editor using the database owner.
BEGIN;

CREATE TABLE IF NOT EXISTS public.sepcs_parking_slots (
  id text PRIMARY KEY CHECK (id IN ('A01','A02','A03','A04')),
  reservation_user uuid REFERENCES auth.users(id),
  reserved_until timestamptz,
  active_session uuid,
  CHECK ((reservation_user IS NULL) = (reserved_until IS NULL))
);
INSERT INTO public.sepcs_parking_slots(id) VALUES ('A01'),('A02'),('A03'),('A04')
ON CONFLICT DO NOTHING;

-- An OPEN session records the user's claim. Charging is established by device telemetry.
CREATE TABLE IF NOT EXISTS public.sepcs_parking_sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users(id),
  slot_id text NOT NULL REFERENCES public.sepcs_parking_slots(id),
  requested_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz,
  target_soc integer NOT NULL DEFAULT 80 CHECK (target_soc BETWEEN 1 AND 100)
);
CREATE UNIQUE INDEX IF NOT EXISTS sepcs_one_session_per_slot
ON public.sepcs_parking_sessions(slot_id) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS sepcs_one_session_per_user
ON public.sepcs_parking_sessions(user_id) WHERE ended_at IS NULL;

CREATE TABLE IF NOT EXISTS public.sepcs_device_commands (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users(id),
  session_id uuid NOT NULL REFERENCES public.sepcs_parking_sessions(id),
  payload jsonb NOT NULL,
  dispatch_state text NOT NULL DEFAULT 'QUEUED'
    CHECK (dispatch_state IN ('QUEUED','SENDING','PUBLISHED','UNKNOWN')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public.sepcs_parking_requests (
  user_id uuid NOT NULL REFERENCES auth.users(id),
  id uuid NOT NULL,
  fingerprint jsonb NOT NULL,
  result jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id,id)
);

ALTER TABLE public.sepcs_parking_slots ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sepcs_parking_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sepcs_device_commands ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sepcs_parking_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sepcs_parking_slots, public.sepcs_parking_sessions,
  public.sepcs_device_commands, public.sepcs_parking_requests FROM anon, authenticated;
GRANT SELECT ON public.sepcs_parking_sessions, public.sepcs_device_commands,
  public.sepcs_parking_requests TO authenticated;
DROP POLICY IF EXISTS sepcs_own_sessions ON public.sepcs_parking_sessions;
CREATE POLICY sepcs_own_sessions ON public.sepcs_parking_sessions
  FOR SELECT TO authenticated USING (user_id=auth.uid());
DROP POLICY IF EXISTS sepcs_own_commands ON public.sepcs_device_commands;
CREATE POLICY sepcs_own_commands ON public.sepcs_device_commands
  FOR SELECT TO authenticated USING (user_id=auth.uid());
DROP POLICY IF EXISTS sepcs_own_requests ON public.sepcs_parking_requests;
CREATE POLICY sepcs_own_requests ON public.sepcs_parking_requests
  FOR SELECT TO authenticated USING (user_id=auth.uid());

CREATE OR REPLACE FUNCTION public.sepcs_parking_summary()
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF auth.uid() IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
  RETURN (SELECT jsonb_agg(jsonb_build_object(
    'id',id,
    'reserved',reservation_user IS NOT NULL AND reserved_until>now(),
    'reservedUntil',CASE WHEN reserved_until>now() THEN reserved_until ELSE NULL END,
    'reservedByMe',reservation_user=auth.uid() AND reserved_until>now(),
    'hasSession',active_session IS NOT NULL,
    'sessionByMe',EXISTS(SELECT 1 FROM public.sepcs_parking_sessions s
      WHERE s.id=active_session AND s.user_id=auth.uid())
  ) ORDER BY id) FROM public.sepcs_parking_slots);
END;
$$;

CREATE OR REPLACE FUNCTION public.sepcs_parking_action(
  p_action text, p_slot text, p_request_id uuid, p_target_soc integer DEFAULT 80
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
  actor uuid:=auth.uid();
  slot_row public.sepcs_parking_slots%ROWTYPE;
  session_row public.sepcs_parking_sessions%ROWTYPE;
  prior public.sepcs_parking_requests%ROWTYPE;
  request_fingerprint jsonb;
  answer jsonb;
  command_id uuid;
BEGIN
  IF actor IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
  IF p_action IS NULL OR p_action NOT IN ('reserve','cancel-reservation','start-session','stop-charge','finish-session')
    OR p_slot IS NULL OR p_slot NOT IN ('A01','A02','A03','A04') OR p_request_id IS NULL
    OR p_target_soc IS NULL OR p_target_soc NOT BETWEEN 1 AND 100
  THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
  request_fingerprint:=jsonb_build_object('action',p_action,'slotId',p_slot,'targetSoc',p_target_soc);
  -- Serialize retries by user, then competing claims by parking slot.
  PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,0));
  SELECT * INTO prior FROM public.sepcs_parking_requests WHERE user_id=actor AND id=p_request_id;
  IF FOUND THEN
    IF prior.fingerprint<>request_fingerprint THEN RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT' USING ERRCODE='P0001'; END IF;
    RETURN prior.result;
  END IF;
  SELECT * INTO slot_row FROM public.sepcs_parking_slots WHERE id=p_slot FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
  IF slot_row.reserved_until<=now() THEN
    UPDATE public.sepcs_parking_slots SET reservation_user=NULL,reserved_until=NULL WHERE id=p_slot;
    slot_row.reservation_user:=NULL; slot_row.reserved_until:=NULL;
  END IF;
  IF slot_row.active_session IS NOT NULL THEN
    SELECT * INTO session_row FROM public.sepcs_parking_sessions WHERE id=slot_row.active_session;
  END IF;

  IF p_action='reserve' THEN
    IF slot_row.active_session IS NOT NULL OR
      (slot_row.reservation_user IS NOT NULL AND slot_row.reservation_user<>actor)
    THEN RAISE EXCEPTION 'SLOT_BUSY' USING ERRCODE='P0001'; END IF;
    IF EXISTS(SELECT 1 FROM public.sepcs_parking_sessions WHERE user_id=actor AND ended_at IS NULL)
      OR EXISTS(SELECT 1 FROM public.sepcs_parking_slots WHERE id<>p_slot AND reservation_user=actor AND reserved_until>now())
    THEN RAISE EXCEPTION 'ALREADY_CLAIMED' USING ERRCODE='P0001'; END IF;
    UPDATE public.sepcs_parking_slots SET reservation_user=actor,reserved_until=now()+interval '5 minutes' WHERE id=p_slot;
    answer:=jsonb_build_object('slotId',p_slot,'status','RESERVED','reservedUntil',now()+interval '5 minutes');
  ELSIF p_action='cancel-reservation' THEN
    IF slot_row.reservation_user IS DISTINCT FROM actor THEN RAISE EXCEPTION 'NOT_OWNER' USING ERRCODE='P0001'; END IF;
    UPDATE public.sepcs_parking_slots SET reservation_user=NULL,reserved_until=NULL WHERE id=p_slot;
    answer:=jsonb_build_object('slotId',p_slot,'status','CANCELLED');
  ELSIF p_action='start-session' THEN
    IF slot_row.active_session IS NOT NULL OR
      (slot_row.reservation_user IS NOT NULL AND slot_row.reservation_user<>actor)
    THEN RAISE EXCEPTION 'SLOT_BUSY' USING ERRCODE='P0001'; END IF;
    IF EXISTS(SELECT 1 FROM public.sepcs_parking_sessions WHERE user_id=actor AND ended_at IS NULL)
      OR EXISTS(SELECT 1 FROM public.sepcs_parking_slots WHERE id<>p_slot AND reservation_user=actor AND reserved_until>now())
    THEN RAISE EXCEPTION 'ALREADY_CLAIMED' USING ERRCODE='P0001'; END IF;
    INSERT INTO public.sepcs_parking_sessions(user_id,slot_id,target_soc)
      VALUES(actor,p_slot,p_target_soc) RETURNING * INTO session_row;
    UPDATE public.sepcs_parking_slots SET active_session=session_row.id,reservation_user=NULL,reserved_until=NULL WHERE id=p_slot;
    INSERT INTO public.sepcs_device_commands(user_id,session_id,payload)
      VALUES(actor,session_row.id,jsonb_build_object('slotId',p_slot,'pillarState','CHARGING')) RETURNING id INTO command_id;
    answer:=jsonb_build_object('slotId',p_slot,'sessionId',session_row.id,'commandId',command_id,'status','QUEUED');
  ELSE
    IF session_row.id IS NULL OR session_row.user_id<>actor THEN RAISE EXCEPTION 'NOT_OWNER' USING ERRCODE='P0001'; END IF;
    IF p_action='stop-charge' THEN
      INSERT INTO public.sepcs_device_commands(user_id,session_id,payload)
        VALUES(actor,session_row.id,jsonb_build_object('slotId',p_slot,'pillarState','STOP')) RETURNING id INTO command_id;
      answer:=jsonb_build_object('slotId',p_slot,'sessionId',session_row.id,'commandId',command_id,'status','QUEUED');
    ELSE
      IF EXISTS(SELECT 1 FROM public.sepcs_device_commands WHERE session_id=session_row.id AND dispatch_state IN ('QUEUED','SENDING'))
      THEN RAISE EXCEPTION 'COMMAND_PENDING' USING ERRCODE='P0001'; END IF;
      UPDATE public.sepcs_parking_sessions SET ended_at=now() WHERE id=session_row.id;
      UPDATE public.sepcs_parking_slots SET active_session=NULL WHERE id=p_slot;
      answer:=jsonb_build_object('slotId',p_slot,'sessionId',session_row.id,'status','CLOSED');
    END IF;
  END IF;
  INSERT INTO public.sepcs_parking_requests(user_id,id,fingerprint,result) VALUES(actor,p_request_id,request_fingerprint,answer);
  RETURN answer;
END;
$$;

CREATE OR REPLACE FUNCTION public.sepcs_claim_command(p_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE command_row public.sepcs_device_commands%ROWTYPE;
BEGIN
  UPDATE public.sepcs_device_commands SET dispatch_state='SENDING',updated_at=now()
    WHERE id=p_id AND user_id=auth.uid() AND dispatch_state='QUEUED'
      AND EXISTS(SELECT 1 FROM public.sepcs_parking_sessions s WHERE s.id=session_id AND s.ended_at IS NULL)
    RETURNING * INTO command_row;
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN to_jsonb(command_row);
END;
$$;
CREATE OR REPLACE FUNCTION public.sepcs_finish_command(p_id uuid,p_state text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF p_state IS NULL OR p_state NOT IN ('PUBLISHED','UNKNOWN') THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
  UPDATE public.sepcs_device_commands SET dispatch_state=p_state,updated_at=now()
    WHERE id=p_id AND user_id=auth.uid() AND dispatch_state='SENDING';
END;
$$;
REVOKE ALL ON FUNCTION public.sepcs_parking_summary(), public.sepcs_parking_action(text,text,uuid,integer),
  public.sepcs_claim_command(uuid), public.sepcs_finish_command(uuid,text) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.sepcs_parking_summary(), public.sepcs_parking_action(text,text,uuid,integer),
  public.sepcs_claim_command(uuid), public.sepcs_finish_command(uuid,text) TO authenticated;
NOTIFY pgrst, 'reload schema';
COMMIT;

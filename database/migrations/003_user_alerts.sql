BEGIN;
CREATE TABLE IF NOT EXISTS public.sepcs_alert_reads(
 user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 event_id bigint NOT NULL REFERENCES public.safety_events(id) ON DELETE CASCADE,
 read_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(user_id,event_id)
);
ALTER TABLE public.sepcs_alert_reads ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sepcs_alert_reads FROM anon,authenticated;
CREATE OR REPLACE FUNCTION public.sepcs_user_alerts()
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE watched text;
BEGIN
 IF auth.uid() IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
 SELECT watched_slot INTO watched FROM public.user_profiles WHERE id=auth.uid();
 IF NOT FOUND THEN RAISE EXCEPTION 'PROFILE_NOT_FOUND' USING ERRCODE='P0001'; END IF;
 RETURN (SELECT coalesce(jsonb_agg(to_jsonb(a)||jsonb_build_object('id',a.id::text)),'[]'::jsonb) FROM (
  SELECT e.*,r.read_at FROM public.safety_events e LEFT JOIN public.sepcs_alert_reads r ON r.event_id=e.id AND r.user_id=auth.uid()
  WHERE watched='ALL' OR e.slot_id=watched OR e.slot_id='ALL' OR e.slot_id IS NULL
  ORDER BY e.created_at DESC,e.id DESC LIMIT 30
 ) a);
END;
$$;
CREATE OR REPLACE FUNCTION public.sepcs_read_alert(p_event bigint)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE watched text;
BEGIN
 IF auth.uid() IS NULL THEN RAISE EXCEPTION 'UNAUTHENTICATED' USING ERRCODE='P0001'; END IF;
 SELECT watched_slot INTO watched FROM public.user_profiles WHERE id=auth.uid();
 IF watched IS NULL OR NOT EXISTS(SELECT 1 FROM public.safety_events WHERE id=p_event AND (watched='ALL' OR slot_id=watched OR slot_id='ALL' OR slot_id IS NULL))
 THEN RAISE EXCEPTION 'NOT_FOUND' USING ERRCODE='P0001'; END IF;
 INSERT INTO public.sepcs_alert_reads(user_id,event_id) VALUES(auth.uid(),p_event) ON CONFLICT DO NOTHING;
END;
$$;
REVOKE ALL ON FUNCTION public.sepcs_user_alerts(),public.sepcs_read_alert(bigint) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_user_alerts(),public.sepcs_read_alert(bigint) TO authenticated;
NOTIFY pgrst,'reload schema';
COMMIT;

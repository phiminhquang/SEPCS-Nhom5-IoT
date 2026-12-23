BEGIN;
ALTER TABLE public.sepcs_parking_sessions
 ADD COLUMN IF NOT EXISTS charging_started_at timestamptz,
 ADD COLUMN IF NOT EXISTS charging_seconds numeric NOT NULL DEFAULT 0,
 ADD COLUMN IF NOT EXISTS measurement_complete boolean NOT NULL DEFAULT true,
 ADD COLUMN IF NOT EXISTS max_temp_c numeric,
 ADD COLUMN IF NOT EXISTS energy_start_kwh numeric,
 ADD COLUMN IF NOT EXISTS energy_last_kwh numeric,
 ADD COLUMN IF NOT EXISTS energy_kwh numeric,
 ADD COLUMN IF NOT EXISTS energy_valid boolean NOT NULL DEFAULT true,
 ADD COLUMN IF NOT EXISTS observed_boot text,
 ADD COLUMN IF NOT EXISTS observed_at timestamptz,
 ADD COLUMN IF NOT EXISTS observed_power numeric,
 ADD COLUMN IF NOT EXISTS occupied_seen_at timestamptz,
 ADD COLUMN IF NOT EXISTS empty_since timestamptz,
 ADD COLUMN IF NOT EXISTS empty_samples integer NOT NULL DEFAULT 0,
 ADD COLUMN IF NOT EXISTS end_reason text;
ALTER TABLE public.sepcs_device_commands
 ADD COLUMN IF NOT EXISTS target_boot_id text,
 ADD COLUMN IF NOT EXISTS sent_command_seq bigint,
 ADD COLUMN IF NOT EXISTS ack_status text CHECK(ack_status IN ('PROCESSED','BOOT_MISMATCH','BOOT_CHANGED','STALE_COMMAND')),
 ADD COLUMN IF NOT EXISTS ack_at timestamptz,
 ADD COLUMN IF NOT EXISTS ack_boot_id text;
ALTER TABLE public.sepcs_device_commands ALTER COLUMN session_id DROP NOT NULL;
CREATE OR REPLACE FUNCTION public.sepcs_queue_control(p_id uuid,p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE r public.sepcs_device_commands%ROWTYPE;k integer;
BEGIN
 PERFORM public.sepcs_require_admin();
 SELECT count(*) INTO k FROM jsonb_object_keys(p_payload);
 IF NOT ((k=1 AND (p_payload->>'action' IN ('emergency','reset','arm') OR p_payload->>'gate' IN ('OPEN','CLOSED') OR p_payload->>'buzzer' IN ('ON','OFF') OR (p_payload->>'fanLevel' IN ('0','80','100') AND jsonb_typeof(p_payload->'fanLevel')='number'))) OR (k=2 AND p_payload->>'slotId' IN ('A01','A02','A03','A04') AND p_payload->>'pillarState' IN ('CHARGING','STOP'))) IS TRUE THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
 INSERT INTO public.sepcs_device_commands(id,user_id,session_id,payload)VALUES(p_id,auth.uid(),NULL,p_payload) RETURNING * INTO r;
 RETURN to_jsonb(r);
END;$$;
REVOKE ALL ON FUNCTION public.sepcs_queue_control(uuid,jsonb) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_queue_control(uuid,jsonb) TO authenticated;
CREATE OR REPLACE FUNCTION public.sepcs_claim_command(p_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE r public.sepcs_device_commands%ROWTYPE;
BEGIN
 UPDATE public.sepcs_device_commands SET dispatch_state='SENDING',updated_at=now()
 WHERE id=p_id AND user_id=auth.uid() AND dispatch_state='QUEUED'
 AND ((session_id IS NULL AND public.is_sepcs_admin()) OR EXISTS(SELECT 1 FROM public.sepcs_parking_sessions s WHERE s.id=session_id AND s.ended_at IS NULL)) RETURNING * INTO r;
 IF NOT FOUND THEN RETURN NULL; END IF;RETURN to_jsonb(r);
END;$$;
CREATE TABLE IF NOT EXISTS public.sepcs_device_checkpoint(
 lot_id text PRIMARY KEY,boot_id text NOT NULL,seq bigint NOT NULL,
 observed_at timestamptz NOT NULL,retired_boots text[] NOT NULL DEFAULT '{}'
);
ALTER TABLE public.sepcs_device_checkpoint ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sepcs_device_checkpoint FROM PUBLIC,anon,authenticated;

CREATE OR REPLACE FUNCTION public.sepcs_bind_command_boot(p_id uuid,p_boot text,p_seq bigint)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
 IF p_boot IS NULL OR p_boot !~ '^[a-f0-9]{32}$' OR p_seq IS NULL OR p_seq<1 THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
 UPDATE public.sepcs_device_commands SET target_boot_id=p_boot,sent_command_seq=p_seq
 WHERE id=p_id AND user_id=auth.uid() AND dispatch_state='SENDING' AND target_boot_id IS NULL;
END;$$;
REVOKE ALL ON FUNCTION public.sepcs_bind_command_boot(uuid,text,bigint) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_bind_command_boot(uuid,text,bigint) TO authenticated;

CREATE OR REPLACE FUNCTION public.sepcs_record_device_ack(p_id uuid,p_boot text,p_status text,p_seq bigint)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
 IF p_status IS NULL OR p_status NOT IN ('PROCESSED','BOOT_MISMATCH','STALE_COMMAND') OR p_boot IS NULL OR p_boot !~ '^[a-f0-9]{32}$' THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
 UPDATE public.sepcs_device_commands SET ack_status=p_status,ack_at=clock_timestamp(),ack_boot_id=p_boot
 WHERE id=p_id AND target_boot_id IS NOT NULL AND sent_command_seq=p_seq AND ack_status IS NULL
 AND (p_status IN ('PROCESSED','STALE_COMMAND') AND target_boot_id=p_boot OR p_status='BOOT_MISMATCH' AND target_boot_id<>p_boot);
 RETURN FOUND;
END;$$;
REVOKE ALL ON FUNCTION public.sepcs_record_device_ack(uuid,text,text,bigint) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.sepcs_record_device_ack(uuid,text,text,bigint) TO service_role;

CREATE OR REPLACE FUNCTION public.sepcs_reconcile_device(p_snapshot jsonb)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE cp public.sepcs_device_checkpoint%ROWTYPE;s public.sepcs_parking_sessions%ROWTYPE;
 item jsonb;b text:=p_snapshot->>'deviceBootId';n bigint:=(p_snapshot->>'deviceSeq')::bigint;
 t timestamptz:=clock_timestamp();gap numeric;v_energy numeric;v_temp numeric;v_power numeric;fresh boolean;closed integer:=0;
BEGIN
 IF b IS NULL OR b !~ '^[a-f0-9]{32}$' OR n IS NULL OR n<1 OR (p_snapshot->>'protocolVersion') IS DISTINCT FROM '3'
 OR coalesce(jsonb_array_length(p_snapshot->'slots'),0)<>4 OR (SELECT count(DISTINCT value->>'id') FROM jsonb_array_elements(p_snapshot->'slots') WHERE value->>'id' IN ('A01','A02','A03','A04'))<>4 THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
 PERFORM pg_advisory_xact_lock(730008);
 SELECT * INTO cp FROM public.sepcs_device_checkpoint WHERE lot_id='lot1' FOR UPDATE;
 IF FOUND THEN
  IF b=ANY(cp.retired_boots) OR (b=cp.boot_id AND n<=cp.seq) THEN RETURN 0; END IF;
  IF b<>cp.boot_id THEN
   UPDATE public.sepcs_device_commands SET ack_status='BOOT_CHANGED',ack_at=t,ack_boot_id=b
   WHERE target_boot_id=cp.boot_id AND ack_status IS NULL;
   cp.retired_boots:=array_append(cp.retired_boots,cp.boot_id);
   -- Fail closed rather than forget old boot IDs and accept their replay.
   IF cardinality(cp.retired_boots)>4096 THEN RAISE EXCEPTION 'BOOT_HISTORY_LIMIT'; END IF;
  END IF;
 ELSE cp.retired_boots:='{}'; END IF;
 INSERT INTO public.sepcs_device_checkpoint VALUES('lot1',b,n,t,cp.retired_boots)
 ON CONFLICT(lot_id) DO UPDATE SET boot_id=b,seq=n,observed_at=t,retired_boots=excluded.retired_boots;
 FOR item IN SELECT value FROM jsonb_array_elements(p_snapshot->'slots') LOOP
  -- Same slot lock order as the foreground parking action: slot before session.
  PERFORM 1 FROM public.sepcs_parking_slots WHERE id=item->>'id' FOR UPDATE;
  SELECT * INTO s FROM public.sepcs_parking_sessions WHERE slot_id=item->>'id' AND ended_at IS NULL FOR UPDATE;
  IF NOT FOUND THEN CONTINUE; END IF;
  gap:=extract(epoch FROM(t-s.observed_at));
  fresh:=s.observed_boot=b AND gap BETWEEN 0 AND 15;
  v_power:=(item->>'chargePower')::numeric;v_energy:=(item->>'energy_kwh_total')::numeric;v_temp:=CASE WHEN item->>'tempOk'='true' THEN (item->>'tempC')::numeric ELSE NULL END;
  IF v_power<0 OR v_power>100 OR v_energy<0 OR v_temp NOT BETWEEN -55 AND 125 THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
  IF s.observed_at IS NOT NULL AND NOT fresh THEN s.measurement_complete:=false;s.energy_valid:=false; END IF;
  IF fresh AND s.observed_power>0 AND v_power>0 AND item->>'status'='CHARGING' THEN s.charging_seconds:=s.charging_seconds+gap; END IF;
  IF item->>'status'='CHARGING' AND v_power>0 THEN s.charging_started_at:=coalesce(s.charging_started_at,t); END IF;
  IF v_temp IS NOT NULL THEN s.max_temp_c:=greatest(s.max_temp_c,v_temp); END IF;
  IF v_energy IS NOT NULL THEN
   IF s.energy_last_kwh IS NOT NULL AND v_energy<s.energy_last_kwh THEN s.energy_valid:=false; END IF;
   s.energy_start_kwh:=coalesce(s.energy_start_kwh,v_energy);s.energy_last_kwh:=v_energy;
  END IF;
  IF item->>'occupied'='true' THEN s.occupied_seen_at:=t; END IF;
  IF item->>'occupied'='false' AND item->>'status'='EMPTY' AND v_power=0
    AND item->>'ultraOk'='true' AND coalesce(p_snapshot->>'camOccluded','false')='false' THEN
   IF fresh THEN s.empty_samples:=s.empty_samples+1;s.empty_since:=coalesce(s.empty_since,t);
   ELSE s.empty_samples:=1;s.empty_since:=t; END IF;
  ELSE s.empty_samples:=0;s.empty_since:=NULL; END IF;
  IF s.occupied_seen_at IS NOT NULL AND s.empty_samples>=3 AND t-s.empty_since>=interval '5 seconds'
   AND NOT EXISTS(SELECT 1 FROM public.sepcs_device_commands WHERE session_id=s.id AND ack_status IS NULL AND dispatch_state<>'REVIEWED') THEN
   s.ended_at:=t;s.end_reason:='VEHICLE_DEPARTED';
   UPDATE public.sepcs_parking_slots SET active_session=NULL WHERE id=s.slot_id AND active_session=s.id;
   closed:=closed+1;
  END IF;
  UPDATE public.sepcs_parking_sessions SET charging_started_at=s.charging_started_at,charging_seconds=s.charging_seconds,
   measurement_complete=s.measurement_complete,max_temp_c=s.max_temp_c,energy_start_kwh=s.energy_start_kwh,energy_last_kwh=s.energy_last_kwh,
   energy_valid=s.energy_valid,energy_kwh=CASE WHEN s.energy_valid AND s.energy_last_kwh IS NOT NULL THEN s.energy_last_kwh-s.energy_start_kwh ELSE NULL END,
   observed_boot=b,observed_at=t,observed_power=v_power,occupied_seen_at=s.occupied_seen_at,
   empty_samples=s.empty_samples,empty_since=s.empty_since,ended_at=s.ended_at,end_reason=s.end_reason WHERE id=s.id;
 END LOOP;
 RETURN closed;
END;$$;
REVOKE ALL ON FUNCTION public.sepcs_reconcile_device(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.sepcs_reconcile_device(jsonb) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;

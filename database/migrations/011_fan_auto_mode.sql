-- 011: Them che do quat "Tu dong" (fanLevel = -1) cho Web SEPCS: ESP32 tu chon muc quat theo nhiet do / khi gas.
-- Muc thu cong 0/80/100 van chi la muc toi thieu: su co (>= 40C, >= 50C, khi gas, P0) van tu nang quat len 80/100%.
BEGIN;
CREATE OR REPLACE FUNCTION public.sepcs_queue_control(p_id uuid,p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE r public.sepcs_device_commands%ROWTYPE;k integer;
BEGIN
 PERFORM public.sepcs_require_admin();
 SELECT count(*) INTO k FROM jsonb_object_keys(p_payload);
 IF NOT ((k=1 AND (p_payload->>'action' IN ('emergency','reset','arm') OR p_payload->>'gate' IN ('OPEN','CLOSED') OR p_payload->>'buzzer' IN ('ON','OFF') OR (p_payload->>'fanLevel' IN ('-1','0','80','100') AND jsonb_typeof(p_payload->'fanLevel')='number'))) OR (k=2 AND p_payload->>'slotId' IN ('A01','A02','A03','A04') AND p_payload->>'pillarState' IN ('CHARGING','STOP'))) IS TRUE THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
 INSERT INTO public.sepcs_device_commands(id,user_id,session_id,payload)VALUES(p_id,auth.uid(),NULL,p_payload) RETURNING * INTO r;
 RETURN to_jsonb(r);
END;$$;
REVOKE ALL ON FUNCTION public.sepcs_queue_control(uuid,jsonb) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_queue_control(uuid,jsonb) TO authenticated;
COMMIT;

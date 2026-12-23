-- 012: Cho phep 2 lenh moi tu Web SEPCS (truoc day bi sepcs_queue_control tu choi INVALID_REQUEST):
--   {"gateMode":"AUTO"}               : nut tron xoay (ve mac dinh) cua Barie / Dieu khien tong -> Barie theo Camera
--   {"relayMode":"ON"|"OFF"|"AUTO"}  : Bat / Tat / Tu dong Relay tong D22 thong thuong (khong kich P0)
BEGIN;
CREATE OR REPLACE FUNCTION public.sepcs_queue_control(p_id uuid,p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE r public.sepcs_device_commands%ROWTYPE;k integer;
BEGIN
 PERFORM public.sepcs_require_admin();
 SELECT count(*) INTO k FROM jsonb_object_keys(p_payload);
 IF NOT ((k=1 AND (p_payload->>'action' IN ('emergency','reset','arm')
                   OR p_payload->>'gate' IN ('OPEN','CLOSED')
                   OR p_payload->>'gateMode' = 'AUTO'
                   OR p_payload->>'relayMode' IN ('ON','OFF','AUTO')
                   OR p_payload->>'buzzer' IN ('ON','OFF')
                   OR (p_payload->>'fanLevel' IN ('-1','0','80','100') AND jsonb_typeof(p_payload->'fanLevel')='number')))
         OR (k=2 AND p_payload->>'slotId' IN ('A01','A02','A03','A04') AND p_payload->>'pillarState' IN ('CHARGING','STOP'))) IS TRUE
 THEN RAISE EXCEPTION 'INVALID_REQUEST'; END IF;
 INSERT INTO public.sepcs_device_commands(id,user_id,session_id,payload)VALUES(p_id,auth.uid(),NULL,p_payload) RETURNING * INTO r;
 RETURN to_jsonb(r);
END;$$;
REVOKE ALL ON FUNCTION public.sepcs_queue_control(uuid,jsonb) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_queue_control(uuid,jsonb) TO authenticated;
COMMIT;

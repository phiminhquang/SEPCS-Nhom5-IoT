BEGIN;
CREATE OR REPLACE FUNCTION public.sepcs_require_admin()
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
 IF auth.uid() IS NULL OR NOT EXISTS(SELECT 1 FROM public.user_profiles WHERE id=auth.uid() AND role='admin')
 THEN RAISE EXCEPTION 'FORBIDDEN' USING ERRCODE='P0001'; END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.sepcs_search_history(
 p_kind text,p_pattern text DEFAULT '',p_slot text DEFAULT NULL,
 p_from timestamptz DEFAULT NULL,p_to timestamptz DEFAULT NULL,
 p_limit integer DEFAULT 50,p_offset integer DEFAULT 0
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public SET statement_timeout='3s' AS $$
DECLARE table_name text;time_column text;search_columns text;where_clause text;rows_json jsonb;row_count bigint;
BEGIN
 PERFORM public.sepcs_require_admin();
 IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 1000 OR p_offset IS NULL OR p_offset NOT BETWEEN 0 AND 100000
  OR p_pattern IS NULL OR length(p_pattern)>256
  OR (p_slot IS NOT NULL AND p_slot NOT IN ('A01','A02','A03','A04'))
  OR (p_from IS NOT NULL AND p_to IS NOT NULL AND p_from>p_to)
 THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
 CASE p_kind
  WHEN 'telemetry' THEN table_name:='telemetry_logs';time_column:='created_at';search_columns:='concat_ws('' '',t.slot_id,t.occupancy,t.alignment,t.cable_state,t.fsm_state)';
  WHEN 'sessions' THEN table_name:='charging_sessions';time_column:='started_at';search_columns:='concat_ws('' '',t.slot_id,t.stop_reason)';
  WHEN 'safety' THEN table_name:='safety_events';time_column:='created_at';search_columns:='concat_ws('' '',t.slot_id,t.severity,t.event_type,t.message)';
  ELSE RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001';
 END CASE;
 -- Identifiers are selected above. Search values are bound parameters.
 where_clause:=format('($1 IS NULL OR t.slot_id=$1) AND ($2 IS NULL OR t.%I >= $2) AND ($3 IS NULL OR t.%I <= $3) AND ($4='''' OR %s ~* $4)',time_column,time_column,search_columns);
 EXECUTE format('SELECT count(*) FROM public.%I t WHERE %s',table_name,where_clause)
  INTO row_count USING p_slot,p_from,p_to,p_pattern;
 EXECUTE format('SELECT coalesce(jsonb_agg(result),''[]''::jsonb) FROM (SELECT t.* FROM public.%I t WHERE %s ORDER BY t.%I DESC,t.id DESC LIMIT $5 OFFSET $6) result',table_name,where_clause,time_column)
  INTO rows_json USING p_slot,p_from,p_to,p_pattern,p_limit,p_offset;
 RETURN jsonb_build_object('data',rows_json,'total',row_count,'limit',p_limit,'offset',p_offset);
END;
$$;

ALTER TABLE public.sepcs_device_commands ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;
ALTER TABLE public.sepcs_device_commands ADD COLUMN IF NOT EXISTS reviewed_by uuid REFERENCES auth.users(id);
ALTER TABLE public.sepcs_device_commands ADD COLUMN IF NOT EXISTS review_note text;
ALTER TABLE public.sepcs_device_commands DROP CONSTRAINT IF EXISTS sepcs_device_commands_dispatch_state_check;
ALTER TABLE public.sepcs_device_commands ADD CONSTRAINT sepcs_device_commands_dispatch_state_check
 CHECK(dispatch_state IN ('QUEUED','SENDING','PUBLISHED','UNKNOWN','REVIEWED'));

CREATE OR REPLACE FUNCTION public.sepcs_admin_commands()
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
 PERFORM public.sepcs_require_admin();
 RETURN (SELECT coalesce(jsonb_agg(c),'[]'::jsonb) FROM (SELECT * FROM public.sepcs_device_commands ORDER BY created_at DESC LIMIT 100) c);
END;
$$;
CREATE OR REPLACE FUNCTION public.sepcs_review_command(p_id uuid,p_expected text,p_note text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE command_row public.sepcs_device_commands%ROWTYPE;
BEGIN
 PERFORM public.sepcs_require_admin();
 IF p_note IS NULL OR length(trim(p_note)) NOT BETWEEN 1 AND 500
 OR p_expected IS NULL OR p_expected NOT IN ('QUEUED','SENDING','UNKNOWN')
 THEN RAISE EXCEPTION 'INVALID_REQUEST' USING ERRCODE='P0001'; END IF;
 UPDATE public.sepcs_device_commands SET dispatch_state='REVIEWED',review_note=trim(p_note),reviewed_at=now(),reviewed_by=auth.uid(),updated_at=now()
 WHERE id=p_id AND dispatch_state=p_expected RETURNING * INTO command_row;
 IF NOT FOUND THEN RAISE EXCEPTION 'COMMAND_CHANGED' USING ERRCODE='P0001'; END IF;
 RETURN to_jsonb(command_row);
END;
$$;
REVOKE ALL ON FUNCTION public.sepcs_require_admin(),public.sepcs_search_history(text,text,text,timestamptz,timestamptz,integer,integer),public.sepcs_admin_commands(),public.sepcs_review_command(uuid,text,text) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION public.sepcs_search_history(text,text,text,timestamptz,timestamptz,integer,integer),public.sepcs_admin_commands(),public.sepcs_review_command(uuid,text,text) TO authenticated;
NOTIFY pgrst,'reload schema';
COMMIT;

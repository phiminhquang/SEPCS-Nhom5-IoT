-- Additive migration: public slot occupancy summary (no user or session IDs) for guest checks.
BEGIN;

CREATE OR REPLACE FUNCTION public.sepcs_public_slot_status()
RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  SELECT COALESCE(
    jsonb_agg(
      jsonb_build_object(
        'id', id,
        'reserved', reservation_user IS NOT NULL AND reserved_until > now(),
        'hasSession', active_session IS NOT NULL
      )
      ORDER BY id
    ),
    '[]'::jsonb
  )
  FROM public.sepcs_parking_slots;
$$;

REVOKE ALL ON FUNCTION public.sepcs_public_slot_status() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.sepcs_public_slot_status() TO anon, authenticated;

NOTIFY pgrst, 'reload schema';
COMMIT;

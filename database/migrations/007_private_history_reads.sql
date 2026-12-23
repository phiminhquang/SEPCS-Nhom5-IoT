BEGIN;
-- Keep device/Hub ingestion grants unchanged and align direct history reads with the admin API.
DROP POLICY IF EXISTS "Public read telemetry_logs" ON public.telemetry_logs;
DROP POLICY IF EXISTS "Public read charging_sessions" ON public.charging_sessions;
DROP POLICY IF EXISTS "Public read safety_events" ON public.safety_events;
DROP POLICY IF EXISTS "Admin read telemetry_logs" ON public.telemetry_logs;
DROP POLICY IF EXISTS "Admin read charging_sessions" ON public.charging_sessions;
DROP POLICY IF EXISTS "Admin read safety_events" ON public.safety_events;
REVOKE SELECT ON public.telemetry_logs,public.charging_sessions,public.safety_events FROM anon;
CREATE POLICY "Admin read telemetry_logs" ON public.telemetry_logs FOR SELECT TO authenticated USING(public.is_sepcs_admin());
CREATE POLICY "Admin read charging_sessions" ON public.charging_sessions FOR SELECT TO authenticated USING(public.is_sepcs_admin());
CREATE POLICY "Admin read safety_events" ON public.safety_events FOR SELECT TO authenticated USING(public.is_sepcs_admin());
NOTIFY pgrst,'reload schema';
COMMIT;

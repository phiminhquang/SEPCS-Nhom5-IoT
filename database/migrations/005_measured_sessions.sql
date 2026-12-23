BEGIN;
ALTER TABLE public.charging_sessions ALTER COLUMN start_soc DROP NOT NULL;
ALTER TABLE public.charging_sessions ALTER COLUMN start_soc DROP DEFAULT;
ALTER TABLE public.charging_sessions ALTER COLUMN target_soc DROP NOT NULL;
ALTER TABLE public.charging_sessions ALTER COLUMN target_soc DROP DEFAULT;
ALTER TABLE public.charging_sessions ALTER COLUMN energy_kwh DROP DEFAULT;
ALTER TABLE public.charging_sessions ADD COLUMN IF NOT EXISTS measurement_source text NOT NULL DEFAULT 'legacy';
NOTIFY pgrst,'reload schema';
COMMIT;

import { createClient } from "@supabase/supabase-js";
import { config } from "./env.js";
export function database(token) {
  if (!config.url || !config.key)
    throw Object.assign(new Error("Chưa cấu hình Supabase"), { status: 503 });
  return createClient(config.url, config.key, {
    auth: { persistSession: false, autoRefreshToken: false },
    ...(token
      ? { global: { headers: { Authorization: `Bearer ${token}` } } }
      : {}),
  });
}

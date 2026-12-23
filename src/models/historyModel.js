import { database } from "../config/database.js";
export function escapeRegex(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
export async function history(kind, token, query = {}) {
  const {
    q = "",
    slotId = "",
    from = "",
    to = "",
    limit = 50,
    offset = 0,
  } = query;
  const { data, error } = await database(token).rpc("sepcs_search_history", {
    p_kind: kind,
    p_pattern: escapeRegex(q),
    p_slot: slotId || null,
    p_from: from || null,
    p_to: to || null,
    p_limit: limit,
    p_offset: offset,
  });
  if (error) {
    const missing = ["PGRST202", "42P01", "PGRST205"].includes(error.code);
    throw Object.assign(
      new Error(
        missing
          ? "Chưa cài migration 002 cho tìm kiếm lịch sử"
          : "Không đọc được lịch sử Supabase",
      ),
      { status: missing ? 503 : 502 },
    );
  }
  return data;
}

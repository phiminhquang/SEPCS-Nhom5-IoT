import { database } from "../config/database.js";
function check(error) {
  if (!error) return;
  const missing = ["42P01", "PGRST202", "PGRST205"].includes(error.code);
  const denied = ["PGRST301", "PGRST303"].includes(error.code);
  throw Object.assign(
    new Error(
      missing
        ? "Chưa cài migration 006 cho phiên JWT"
        : denied
          ? "Phiên đăng nhập đã hết hạn"
          : "Không xử lý được phiên đăng nhập",
    ),
    { status: missing ? 503 : denied ? 401 : 502 },
  );
}
async function rpc(token, name, args) {
  const { data, error } = await database(token).rpc(name, args);
  check(error);
  return data;
}
export const jwtSessionModel = {
  async list(token) {
    const { data, error } = await database(token)
      .from("sepcs_jwt_sessions")
      .select("id,created_at,last_used_at,expires_at")
      .is("revoked_at", null)
      .gt("expires_at", new Date().toISOString())
      .order("created_at", { ascending: false })
      .limit(50);
    check(error);
    return data;
  },
  create: (token, id, hash, expires) =>
    rpc(token, "sepcs_create_jwt_session", {
      p_id: id,
      p_hash: hash,
      p_expires: expires,
    }),
  rotate: (token, id, oldHash, newHash) =>
    rpc(token, "sepcs_rotate_jwt_session", {
      p_id: id,
      p_old_hash: oldHash,
      p_new_hash: newHash,
    }),
  revoke: (token, id) => rpc(token, "sepcs_revoke_jwt_session", { p_id: id }),
  async find(token, id) {
    const { data, error } = await database(token)
      .from("sepcs_jwt_sessions")
      .select("id,user_id,expires_at,revoked_at")
      .eq("id", id)
      .maybeSingle();
    check(error);
    return data;
  },
};

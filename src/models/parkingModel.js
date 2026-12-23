import { database } from "../config/database.js";
const messages = {
  COMMAND_PENDING: [
    409,
    "Phiên còn lệnh chưa rõ kết quả gửi. Kiểm tra thiết bị và lệnh trước khi kết thúc",
  ],
  SLOT_BUSY: [409, "Ô đỗ đã được tài khoản khác sử dụng"],
  ALREADY_CLAIMED: [409, "Bạn đang có một ô đỗ hoặc phiên chưa kết thúc"],
  NOT_OWNER: [403, "Bạn không sở hữu phiên sạc này"],
  IDEMPOTENCY_CONFLICT: [409, "Mã yêu cầu đã được dùng cho một thao tác khác"],
  INVALID_REQUEST: [400, "Yêu cầu không hợp lệ"],
  UNAUTHENTICATED: [401, "Yêu cầu đăng nhập"],
};
function check(error) {
  if (!error) return;
  const known = messages[error.message];
  if (known) throw Object.assign(new Error(known[1]), { status: known[0] });
  const missing =
    error.code === "PGRST202" ||
    error.code === "42P01" ||
    error.code === "PGRST205";
  throw Object.assign(
    new Error(
      missing
        ? "Database bãi đỗ chưa được cài đầy đủ. Chạy toàn bộ database/INSTALL.sql trong Supabase SQL Editor rồi bấm Thử lại."
        : "Không xử lý được nghiệp vụ bãi đỗ trên Supabase",
    ),
    { status: missing ? 503 : 502 },
  );
}
export function parkingModel(token) {
  const db = database(token);
  async function rpc(name, args) {
    const { data, error } = await db.rpc(name, args);
    check(error);
    return data;
  }
  async function one(table, id) {
    const { data, error } = await db
      .from(table)
      .select("*")
      .eq("id", id)
      .maybeSingle();
    check(error);
    return data;
  }
  return {
    queueControl: (id, payload) =>
      rpc("sepcs_queue_control", { p_id: id, p_payload: payload }),
    summary: () => rpc("sepcs_parking_summary"),
    publicSummary: () => rpc("sepcs_public_slot_status"),
    async sessions() {
      const { data, error } = await db
        .from("sepcs_parking_sessions")
        .select("*")
        .order("requested_at", { ascending: false })
        .limit(50);
      check(error);
      return data;
    },
    async commands() {
      const { data, error } = await db
        .from("sepcs_device_commands")
        .select("*")
        .order("created_at", { ascending: false })
        .limit(50);
      check(error);
      return data;
    },
    request: (id) => one("sepcs_parking_requests", id),
    command: (id) => one("sepcs_device_commands", id),
    action: (action, body) =>
      rpc("sepcs_parking_action", {
        p_action: action,
        p_slot: body.slotId,
        p_request_id: body.requestId,
        p_target_soc: body.targetSoc,
      }),
    bindBoot: (id, boot, seq) =>
      rpc("sepcs_bind_command_boot", { p_id: id, p_boot: boot, p_seq: seq }),
    claim: (id) => rpc("sepcs_claim_command", { p_id: id }),
    finish: (id, state) =>
      rpc("sepcs_finish_command", { p_id: id, p_state: state }),
  };
}

import { database } from "../config/database.js";
async function rpc(token, name, args) {
  const { data, error } = await database(token).rpc(name, args);
  if (error) {
    const missing = ["PGRST202", "42P01"].includes(error.code);
    throw Object.assign(
      new Error(
        error.message === "COMMAND_CHANGED"
          ? "Lệnh đã thay đổi, vui lòng tải lại"
          : missing
            ? "Chưa cài migration 002"
            : "Không xử lý được lệnh thiết bị",
      ),
      {
        status: error.message === "COMMAND_CHANGED" ? 409 : missing ? 503 : 502,
      },
    );
  }
  return data;
}
export const commandModel = {
  list: (token) => rpc(token, "sepcs_admin_commands"),
  review: (token, body) =>
    rpc(token, "sepcs_review_command", {
      p_id: body.commandId,
      p_expected: body.expected,
      p_note: body.note,
    }),
};

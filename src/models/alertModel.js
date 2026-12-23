import { database } from "../config/database.js";
async function call(token, name, args) {
  const { data, error } = await database(token).rpc(name, args);
  if (error)
    throw Object.assign(
      new Error(
        error.code === "PGRST202"
          ? "Chưa cài migration 003 cho thông báo"
          : "Không xử lý được thông báo",
      ),
      { status: error.code === "PGRST202" ? 503 : 502 },
    );
  return data;
}
export const alertModel = {
  list: (token) => call(token, "sepcs_user_alerts"),
  read: (token, id) => call(token, "sepcs_read_alert", { p_event: id }),
};

import { database } from "../config/database.js";
import { escapeRegex } from "./historyModel.js";
async function rpc(token, name, args) {
  const { data, error } = await database(token).rpc(name, args);
  if (error)
    throw Object.assign(
      new Error(
        error.message === "LAST_ADMIN"
          ? "Phải giữ ít nhất một quản trị viên"
          : error.code === "PGRST202"
            ? "Chưa cài migration 004"
            : "Không cập nhật được tài khoản",
      ),
      {
        status:
          error.message === "LAST_ADMIN"
            ? 409
            : error.code === "PGRST202"
              ? 503
              : 502,
      },
    );
  return data;
}
export const adminUserModel = {
  list: (token, q) =>
    rpc(token, "sepcs_admin_users", { p_pattern: escapeRegex(q) }),
  role: (token, body) =>
    rpc(token, "sepcs_set_user_role", { p_id: body.userId, p_role: body.role }),
};

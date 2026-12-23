import { resolveIdentity, usernameDomain } from "../validators/identity.js";
import { config } from "../config/env.js";
import { database } from "../config/database.js";
export const userModel = {
  signup: async ({ username, email, password, full_name }) => {
    // Có username: tài khoản = <username>@sepcs.vn, email (nếu có) chỉ là email liên hệ / nhận cảnh báo
    const login = username ? username.toLowerCase() : null;
    const resolvedEmail = login ? `${login}@${usernameDomain}` : resolveIdentity(email);
    const contactEmail = login && email ? email.trim().toLowerCase() : "";
    const name = login || resolvedEmail.split("@")[0];
    const db = database();
    if (resolvedEmail.endsWith("@" + usernameDomain)) {
      // Username accounts cannot receive confirmation mail. Check before creating one.
      const response = await fetch(config.url + "/auth/v1/settings", {
        headers: { apikey: config.key },
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok)
        throw Object.assign(
          new Error(
            "Không kiểm tra được cấu hình đăng ký Supabase. Vui lòng thử lại.",
          ),
          { status: 503 },
        );
      const settings = await response.json();
      if (settings.mailer_autoconfirm !== true)
        throw Object.assign(
          new Error(
            "Đăng ký bằng tên đăng nhập cần tắt xác nhận email trong Supabase. Bạn có thể dùng email thật để đăng ký.",
          ),
          { status: 400 },
        );
    }
    return db.auth.signUp({
      email: resolvedEmail,
      password,
      options: {
        data: {
          username: name,
          full_name: full_name || name,
          ...(contactEmail ? { alert_email: contactEmail } : {}),
        },
        emailRedirectTo: config.origin + "/auth/callback",
      },
    });
  },
  recover: async (email) => {
    if (email.toLowerCase().endsWith("@" + usernameDomain))
      throw Object.assign(
        new Error(
          "Tài khoản dùng tên đăng nhập không có email khôi phục. Vui lòng liên hệ quản trị viên để đặt lại mật khẩu.",
        ),
        { status: 400 },
      );
    return database().auth.resetPasswordForEmail(email, {
      redirectTo: config.origin + "/auth/callback",
    });
  },
  async restore(tokens) {
    const db = database();
    const { data, error } = await (tokens.token_hash
      ? db.auth.verifyOtp(tokens)
      : db.auth.setSession(tokens));
    if (error) return { data: null, error };
    const verified = await db.auth.getUser();
    return verified.error
      ? { data: null, error: verified.error }
      : {
          data: { session: data.session, user: verified.data.user },
          error: null,
        };
  },
  async changePassword(tokens, password, userId) {
    const db = database();
    const current = await db.auth.setSession(tokens);
    if (current.error || current.data.user?.id !== userId)
      return { error: new Error("Invalid session") };
    const { error } = await db.auth.updateUser({ password });
    return { error, session: current.data.session };
  },
  async logout(tokens, userId) {
    const db = database();
    const current = await db.auth.setSession(tokens);
    if (current.error || current.data.user?.id !== userId)
      return { error: new Error("Invalid session") };
    return db.auth.signOut({ scope: "local" });
  },
  signIn: ({ email, password }) =>
    database().auth.signInWithPassword({
      email: resolveIdentity(email),
      password,
    }),
  refresh: (refresh_token) => database().auth.refreshSession({ refresh_token }),
  verify: (token) => database(token).auth.getUser(token),
  findRole: (token, id) =>
    database(token).from("user_profiles").select("role").eq("id", id).single(),
  findProfile: (token, id) =>
    database(token)
      .from("user_profiles")
      .select(
        "id,email,username,full_name,role,notify_email,alert_email,watched_slot",
      )
      .eq("id", id)
      .single(),
  updateProfile: (token, id, profile) =>
    database(token).from("user_profiles").update(profile).eq("id", id),
};

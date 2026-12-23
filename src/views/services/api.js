export const base = import.meta.env.VITE_API_URL || "";
let session = null;
let refreshing = null;
let authStatus = "loading",
  authError = "",
  revision = 0,
  restoring = null;
const listeners = new Set();
export function getSession() {
  return session;
}
export function subscribeSession(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
export function getAuthStatus() {
  return authStatus;
}
export function getAuthError() {
  return authError;
}
export function setSession(value) {
  revision++;
  session = value;
  authStatus = value ? "authenticated" : "guest";
  authError = "";
  for (const listener of listeners) listener();
}
async function request(path, body, method, responseType, tokenOverride) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20000);
  try {
    return await performRequest(
      path,
      body,
      method,
      responseType,
      tokenOverride,
      controller.signal,
    );
  } catch (error) {
    if (controller.signal.aborted)
      throw new Error(
        "Máy chủ phản hồi quá lâu. Vui lòng kiểm tra kết nối và thử lại.",
      );
    if (error instanceof TypeError)
      throw new Error(
        "Không kết nối được máy chủ. Vui lòng kiểm tra kết nối và thử lại.",
      );
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}
async function performRequest(
  path,
  body,
  method,
  responseType,
  tokenOverride,
  signal,
) {
  const response = await fetch(base + "/api" + path, {
    signal,
    credentials: "include",
    method: method || (body === undefined ? "GET" : "POST"),
    headers: {
      "Content-Type": "application/json",
      ...(tokenOverride || session?.access_token
        ? { Authorization: "Bearer " + (tokenOverride || session.access_token) }
        : {}),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  if (response.ok && responseType === "blob") return response.blob();
  let data;
  try {
    data = await response.json();
  } catch {
    throw Error("Máy chủ trả về dữ liệu không hợp lệ");
  }
  if (!response.ok)
    throw Object.assign(
      new Error(
        Array.isArray(data.details) && data.details.length
          ? data.details.map((d) => d.message).join(" · ")
          : data.error || "Yêu cầu thất bại",
      ),
      {
        status: response.status,
        ...(data.alert ? { alert: data.alert } : {}),
      },
    );
  return data;
}
export async function api(path, body, options = {}) {
  if (
    restoring &&
    ["/auth/login", "/auth/signup", "/auth/callback"].includes(path)
  )
    await restoring;
  const attemptedToken = session?.access_token;
  const attemptedUserId = session?.user?.id;
  try {
    return await request(path, body, options.method, options.responseType);
  } catch (error) {
    if (
      error.status !== 401 ||
      !session?.access_token ||
      [
        "/auth/login",
        "/auth/signup",
        "/auth/refresh",
        "/auth/callback",
        "/auth/forgot-password",
      ].includes(path)
    )
      throw error;
    if (session?.user?.id !== attemptedUserId)
      throw Object.assign(
        new Error("Tài khoản đã thay đổi. Vui lòng thực hiện lại thao tác."),
        { status: 401 },
      );
    if (session.access_token !== attemptedToken)
      return request(path, body, options.method, options.responseType);
    if (!refreshing) {
      const original = session;
      refreshing = request("/auth/refresh", {})
        .then((tokens) => {
          if (tokens.user?.id && tokens.user.id !== original.user?.id) {
            if (session?.access_token === original.access_token)
              setSession(null);
            throw Object.assign(
              new Error(
                "Tài khoản đăng nhập đã thay đổi. Vui lòng đăng nhập lại.",
              ),
              { status: 401 },
            );
          }
          if (session?.access_token === original.access_token)
            setSession({ ...session, ...tokens });
        })
        .catch((err) => {
          if (
            err.status === 401 &&
            session?.access_token === original.access_token
          )
            setSession(null);
          throw err;
        })
        .finally(() => {
          refreshing = null;
        });
    }
    await refreshing;
    if (session?.user?.id !== attemptedUserId)
      throw Object.assign(
        new Error("Tài khoản đã thay đổi. Vui lòng thực hiện lại thao tác."),
        { status: 401 },
      );
    return request(path, body, options.method, options.responseType);
  }
}

export async function downloadCsv(path, filename) {
  const blob = await api(path, undefined, { responseType: "blob" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function completeAuthCallback() {
  if (authStatus === "loading") setSession(null);
}
export async function restoreSession() {
  if (restoring) return restoring;
  const ticket = revision;
  authStatus = "loading";
  authError = "";
  for (const listener of listeners) listener();
  restoring = (async () => {
    try {
      const restored = await request("/auth/refresh", {});
      const { profile } = await request(
        "/profile",
        undefined,
        undefined,
        undefined,
        restored.access_token,
      );
      if (revision === ticket) setSession({ ...restored, profile });
    } catch (error) {
      if (revision !== ticket) return;
      if (error.status === 401) {
        setSession(null);
        return;
      }
      authStatus = "error";
      authError = error.message;
      for (const listener of listeners) listener();
    } finally {
      restoring = null;
    }
  })();
  return restoring;
}

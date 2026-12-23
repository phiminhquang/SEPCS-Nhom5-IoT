import { config } from "../config/env.js";
function isPrivateLanHost(hostname) {
  if (!hostname) return false;
  if (hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1")
    return true;
  if (/^192\.168\.\d{1,3}\.\d{1,3}$/.test(hostname)) return true;
  if (/^10\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(hostname)) return true;
  const m = hostname.match(/^172\.(\d{1,2})\.\d{1,3}\.\d{1,3}$/);
  return Boolean(m && Number(m[1]) >= 16 && Number(m[1]) <= 31);
}
function isAllowedOrigin(origin, req) {
  try {
    const parsed = new URL(origin);
    if (parsed.origin === new URL(config.origin).origin) return true;
    const reqHost = String(req.headers.host || "").trim();
    if (
      reqHost &&
      parsed.host === reqHost &&
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      isPrivateLanHost(parsed.hostname)
    ) {
      return true;
    }
  } catch {
    return false;
  }
  return false;
}
export function authOrigin(req, res, next) {
  const origin = req.headers.origin;
  if (
    (origin && !isAllowedOrigin(origin, req)) ||
    (!origin && req.headers["sec-fetch-site"] === "cross-site")
  )
    return res
      .status(403)
      .json({ error: "Nguồn yêu cầu xác thực không được phép" });
  next();
}

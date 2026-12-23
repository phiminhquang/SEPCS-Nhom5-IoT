import Joi from "joi";
import { config } from "../config/env.js";
export const refreshCookieName = "sepcs_refresh";
function options() {
  return {
    httpOnly: true,
    secure: config.cookieSecure,
    sameSite: config.cookieSameSite,
    path: "/api/auth",
  };
}
export function assertCookieConfigured() {
  const { error } = Joi.object({
    secure: Joi.boolean().required(),
    sameSite: Joi.string().valid("lax", "strict", "none").required(),
  }).validate({ secure: config.cookieSecure, sameSite: config.cookieSameSite });
  if (error || (config.cookieSameSite === "none" && !config.cookieSecure))
    throw Object.assign(
      new Error(
        "Cấu hình cookie xác thực chưa hợp lệ. SameSite=None cần HTTPS và AUTH_COOKIE_SECURE=true.",
      ),
      { status: 503 },
    );
}
export function setRefreshCookie(res, token, expires) {
  assertCookieConfigured();
  if (config.cookieSameSite === "none" && !config.cookieSecure)
    throw Object.assign(
      new Error("Cookie SameSite=None cần AUTH_COOKIE_SECURE=true và HTTPS"),
      { status: 503 },
    );
  res.cookie(refreshCookieName, token, {
    ...options(),
    expires: new Date(expires * 1000),
  });
}
export function clearRefreshCookie(res) {
  res.clearCookie(refreshCookieName, options());
}

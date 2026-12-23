import Joi from "joi";
export const email = Joi.string()
  .trim()
  .email({ tlds: { allow: false } })
  .max(254);
export const username = Joi.string()
  .trim()
  .pattern(/^[a-z0-9._-]{3,32}$/i)
  .messages({
    "string.pattern.base":
      "Tên đăng nhập gồm 3–32 ký tự: chữ không dấu, số, dấu chấm, gạch dưới hoặc gạch ngang.",
  });
export const loginIdentity = Joi.alternatives().try(email, username).messages({
  "alternatives.match":
    "Nhập email hợp lệ hoặc tên đăng nhập gồm 3–32 ký tự không dấu.",
});
// Retain the username-to-email mapping used by the original SEPCS application.
export const usernameDomain = "sepcs.vn";
export function resolveIdentity(value) {
  const { value: identity, error } = loginIdentity.validate(value);
  if (error)
    throw Object.assign(new Error(error.details[0].message), { status: 400 });
  return identity.includes("@")
    ? identity
    : `${identity.toLowerCase()}@${usernameDomain}`;
}

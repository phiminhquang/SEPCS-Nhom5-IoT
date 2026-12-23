import Joi from "joi";
import { email, loginIdentity, username } from "./identity.js";
export { email } from "./identity.js";
const newPassword = Joi.string().min(6).max(128).messages({
  "string.empty": "Vui lòng nhập mật khẩu",
  "any.required": "Vui lòng nhập mật khẩu",
  "string.min": "Mật khẩu cần ít nhất 6 ký tự",
  "string.max": "Mật khẩu tối đa 128 ký tự",
});
export const loginSchema = Joi.object({
  email: loginIdentity.required(),
  password: Joi.string().min(1).max(128).required(),
});
// Đăng ký: BẮT BUỘC tên đăng nhập + mật khẩu; họ tên và email liên hệ là TUỲ CHỌN.
// (Vẫn nhận dạng cũ { email: "<tên đăng nhập hoặc email>" } khi không gửi username.)
export const signupSchema = Joi.object({
  username: username.empty(""),
  email: Joi.when("username", {
    is: Joi.exist(),
    then: email.empty("").messages({ "string.email": "Email không hợp lệ (có thể để trống)" }),
    otherwise: loginIdentity.empty(""),
  }),
  password: newPassword.required(),
  full_name: Joi.string().trim().max(120).empty(""),
  confirm_password: Joi.string()
    .valid(Joi.ref("password"))
    .messages({ "any.only": "Mật khẩu nhập lại chưa khớp" })
    .required(),
})
  .or("username", "email")
  .messages({ "object.missing": "Vui lòng nhập tên đăng nhập" });
export const refreshSchema = Joi.object({});
export const recoverySchema = Joi.object({ email: email.required() });
export const callbackSchema = Joi.alternatives().try(
  Joi.object({
    access_token: Joi.string().max(8192).required(),
    refresh_token: Joi.string().max(8192).required(),
  }),
  Joi.object({
    token_hash: Joi.string().min(16).max(512).required(),
    type: Joi.string().valid("email", "signup", "recovery").required(),
  }),
);
export const passwordSchema = Joi.object({
  password: newPassword.required(),
  confirm_password: Joi.string()
    .valid(Joi.ref("password"))
    .messages({ "any.only": "Mật khẩu nhập lại chưa khớp" })
    .required(),
});

import { profileSchema } from "../validators/schemas.js";
import { userModel } from "../models/userModel.js";
export async function getProfile(req, res) {
  const { data, error } = await userModel.findProfile(req.token, req.user.id);
  if (error)
    throw Object.assign(new Error("Không đọc được hồ sơ người dùng"), {
      status: 502,
    });
  res.json({ profile: data });
}
export async function updateProfile(req, res) {
  const parsed = profileSchema
    .required()
    .validate(req.body, { convert: false });
  if (parsed.error)
    return res.status(400).json({ error: "Hồ sơ không hợp lệ" });
  const { error } = await userModel.updateProfile(
    req.token,
    req.user.id,
    parsed.value,
  );
  if (error)
    throw Object.assign(new Error("Không cập nhật được hồ sơ"), {
      status: 502,
    });
  await getProfile(req, res);
}

import { adminUserModel } from "../models/adminUserModel.js";
export async function users(req, res) {
  res.json({
    data: await adminUserModel.list(req.token, req.validated.query.q),
  });
}
export async function setRole(req, res) {
  await adminUserModel.role(req.token, req.body);
  res.json({ ok: true });
}

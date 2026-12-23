import { authService } from "../services/authService.js";
import { userModel } from "../models/userModel.js";
export async function authenticate(req, res, next) {
  try {
    const token = req.headers.authorization?.match(/^Bearer (.+)$/i)?.[1];
    if (!token) return res.status(401).json({ error: "Yêu cầu đăng nhập" });
    const { data, error } = await authService.authenticate(token);
    if (error || !data.user)
      return res.status(401).json({ error: "Phiên đăng nhập không hợp lệ" });
    req.user = data.user;
    req.token = data.providerToken;
    req.sessionId = data.sessionId;
    next();
  } catch (e) {
    next(e);
  }
}
export async function admin(req, res, next) {
  try {
    const { data, error } = await userModel.findRole(req.token, req.user.id);
    if (error || data?.role !== "admin")
      return res.status(403).json({ error: "Yêu cầu quyền quản trị" });
    next();
  } catch (e) {
    next(e);
  }
}

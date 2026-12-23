import { createControlService } from "../services/controlService.js";
import { authOrigin } from "../middlewares/authOrigin.js";
import { cameraPhotoModel } from "../models/cameraPhotoModel.js";
import { users, setRole } from "../controllers/adminUserController.js";
import { alerts, readAlert } from "../controllers/alertController.js";
import { commandController } from "../controllers/commandController.js";
import { rateLimit } from "express-rate-limit";
import { parkingRoutes } from "./parking.js";
import { getProfile, updateProfile } from "../controllers/profileController.js";
import { Router } from "express";
import {
  commandSchema,
  loginSchema,
  refreshSchema,
  signupSchema,
  recoverySchema,
  callbackSchema,
  passwordSchema,
  historyQuerySchema,
  reviewCommandSchema,
  readAlertSchema,
  usersQuerySchema,
  roleSchema,
  revokeSessionSchema,
} from "../validators/schemas.js";
import { validate } from "../middlewares/validate.js";
import { authenticate, admin } from "../middlewares/auth.js";
import {
  login,
  refresh,
  signup,
  forgotPassword,
  restoreSession,
  changePassword,
  sessions,
  revokeSession,
  logout,
} from "../controllers/authController.js";
import { list, exportCsv } from "../controllers/historyController.js";
import { cameraRequest } from "../services/cameraService.js";
import { config } from "../config/env.js";
export function routes(mqtt) {
  const r = Router();
  r.get("/health", (_, res) =>
    res.json({
      ok: true,
      databaseConfigured: !!(config.url && config.key),
      mqttConnected: mqtt.connected(),
      reconciliationEnabled: config.reconcileEnabled,
    }),
  );
  r.get("/state", (_, res) => res.json(mqtt.state.snapshot()));
  const desktopNotifyLimit = rateLimit({
    windowMs: 60 * 1000,
    limit: 20,
    standardHeaders: "draft-8",
    legacyHeaders: false,
    message: { error: "Gửi quá nhiều thông báo thử. Vui lòng thử lại sau." },
  });
  r.post(
    "/notify/desktop",
    (req, res, next) => {
      const ip = String(req.socket?.remoteAddress || "");
      if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(ip)) {
        return res
          .status(403)
          .json({ error: "Chỉ hỗ trợ thông báo desktop trên máy cục bộ" });
      }
      next();
    },
    authOrigin,
    desktopNotifyLimit,
    async (req, res) => {
      const b = req.body && typeof req.body === "object" ? req.body : {};
      const title =
        typeof b.title === "string" ? b.title.trim().slice(0, 120) : "";
      if (!title) {
        return res.status(400).json({ error: "Thiếu tiêu đề thông báo" });
      }
      const body =
        typeof b.body === "string" ? b.body.trim().slice(0, 260) : "";
      const key =
        typeof b.key === "string" && b.key.trim()
          ? b.key.trim().slice(0, 80)
          : title.slice(0, 80);
      const severity = ["ok", "warn", "err"].includes(b.severity)
        ? b.severity
        : "ok";
      const actionLabel =
        typeof b.actionLabel === "string"
          ? b.actionLabel.trim().slice(0, 40)
          : "";
      let url = "http://127.0.0.1:3001/";
      if (typeof b.url === "string" && b.url.trim()) {
        const raw = b.url.trim().slice(0, 200);
        if (raw.startsWith("/") && !raw.startsWith("//")) {
          url = raw;
        } else {
          try {
            const parsed = new URL(raw);
            if (
              parsed.protocol === "http:" &&
              (parsed.hostname === "127.0.0.1" ||
                parsed.hostname === "localhost") &&
              parsed.port
            ) {
              url = parsed.toString();
            }
          } catch {}
        }
      }
      try {
        const out = await cameraRequest(
          "/api/desktop-notify",
          {
            key,
            title,
            body,
            severity,
            url,
            ...(actionLabel ? { actionLabel } : {}),
            force: Boolean(b.force),
          },
          2000,
        );
        return res.json({ ok: true, sent: Boolean(out?.sent) });
      } catch {
        return res.json({ ok: false, sent: false });
      }
    },
  );
  const authLimit = rateLimit({
    windowMs: 15 * 60 * 1000,
    limit: 30,
    standardHeaders: "draft-8",
    legacyHeaders: false,
    message: { error: "Bạn đã thử đăng nhập nhiều lần. Vui lòng thử lại sau." },
  });
  r.use("/auth", authOrigin);
  r.post("/auth/login", authLimit, validate(loginSchema), login);
  r.post("/auth/refresh", authLimit, validate(refreshSchema), refresh);
  r.post("/auth/signup", authLimit, validate(signupSchema), signup);
  r.post(
    "/auth/forgot-password",
    authLimit,
    validate(recoverySchema),
    forgotPassword,
  );
  r.post("/auth/callback", authLimit, validate(callbackSchema), restoreSession);
  r.post(
    "/auth/password",
    authLimit,
    authenticate,
    validate(passwordSchema),
    changePassword,
  );
  r.post("/auth/logout", authenticate, validate(refreshSchema), logout);
  r.get("/auth/sessions", authenticate, sessions);
  r.post(
    "/auth/revoke-session",
    authenticate,
    validate(revokeSessionSchema),
    revokeSession,
  );
  r.get("/alerts", authenticate, alerts);
  r.post("/alerts/read", authenticate, validate(readAlertSchema), readAlert);
  r.use("/parking", parkingRoutes(mqtt));
  r.get("/profile", authenticate, getProfile);
  r.patch("/profile", authenticate, updateProfile);
  r.get("/auth/me", authenticate, async (req, res) =>
    res.json({ user: req.user }),
  );
  for (const kind of ["telemetry", "sessions", "safety"]) {
    r.get(
      "/" + kind,
      authenticate,
      admin,
      validate(historyQuerySchema, "query"),
      list(kind),
    );
    r.get(
      "/" + kind + "/export",
      authenticate,
      admin,
      validate(historyQuerySchema, "query"),
      exportCsv(kind),
    );
  }
  r.get(
    "/users",
    authenticate,
    admin,
    validate(usersQuerySchema, "query"),
    users,
  );
  r.post("/users/role", authenticate, admin, validate(roleSchema), setRole);
  const commands = commandController(mqtt);
  r.get("/commands", authenticate, admin, commands.list);
  r.post(
    "/commands/review",
    authenticate,
    admin,
    validate(reviewCommandSchema),
    commands.review,
  );
  const control = createControlService(mqtt);
  r.post("/control", authenticate, admin, async (req, res) => {
    const parsed = commandSchema
      .required()
      .validate(req.body, { convert: false });
    if (parsed.error)
      return res.status(400).json({ error: "Lệnh không hợp lệ" });
    res.status(202).json(await control.execute(req.token, parsed.value));
  });
  r.get("/camera/photos", authenticate, admin, (_, res) =>
    res.json({ data: cameraPhotoModel.list() }),
  );
  r.get("/camera/health", authenticate, admin, async (_, res) =>
    res.json(await cameraRequest("/api/hub/health")),
  );
  r.get("/camera/slots", authenticate, admin, async (_, res) =>
    res.json(await cameraRequest("/api/camera-slots")),
  );
  return r;
}

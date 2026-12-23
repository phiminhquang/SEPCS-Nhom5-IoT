import cookieParser from "cookie-parser";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import express from "express";
import cors from "cors";
import helmet from "helmet";
import { config } from "./config/env.js";
import { routes } from "./routes/api.js";
export function createApp(mqtt, { frontend } = {}) {
  const app = express();
  app.disable("x-powered-by");
  app.use(
    helmet({
      // Web chay HTTP trong mang LAN (dien thoai quet QR -> http://<IP may>:3001).
      // Bo "upgrade-insecure-requests": neu giu, trinh duyet dien thoai ep JS/CSS sang https -> trang trang.
      contentSecurityPolicy: frontend
        ? false
        : {
            useDefaults: true,
            directives: {
              "upgrade-insecure-requests": null,
              "connect-src": ["'self'", "ws:", "wss:"],
            },
          },
      strictTransportSecurity: false,
      crossOriginOpenerPolicy: false,
      originAgentCluster: false,
    }),
    cors({ origin: config.origin, credentials:true }),
    express.json({ limit: "1mb" }),
    cookieParser(),
  );
  app.use("/api", (_, res, next) => {
    res.setHeader("Cache-Control", "no-store");
    next();
  });
  app.use("/api", routes(mqtt));
  app.use("/api", (req, res) =>
    res.status(404).json({ error: "Không tìm thấy endpoint" }),
  );
  const dist = fileURLToPath(new URL("../dist/", import.meta.url));
  if (frontend) {
    app.use(frontend);
  } else if (existsSync(dist + "index.html")) {
    app.use(express.static(dist));
    app.get("/{*path}", (req, res) => res.sendFile(dist + "index.html"));
  }
  app.use((req, res) =>
    res.status(404).json({ error: "Không tìm thấy endpoint" }),
  );
  app.use((err, req, res, next) =>
    res.status(err.status || 500).json({
      error:
        err.type === "entity.parse.failed"
          ? "JSON không hợp lệ"
          : err.status
            ? err.message
            : "Không xử lý được yêu cầu",
      ...(err.status && err.alert ? { alert: err.alert } : {}),
    }),
  );
  return app;
}

import { createReconciliationService } from "./src/services/reconciliationService.js";
import { createServer } from "node:http";
import { Server } from "socket.io";
import { createApp } from "./src/app.js";
import { createMqttService } from "./src/services/mqttService.js";
import { config } from "./src/config/env.js";
const development = process.argv.includes("--dev");
const server = createServer();
const vite = development
  ? await (
      await import("vite")
    ).createServer({
      server: { middlewareMode: true, hmr: { server } },
      appType: "spa",
    })
  : null;
const mqtt = createMqttService();
const reconciliation = createReconciliationService({
  requestAck: (command) => mqtt.requestAck(command),
});
mqtt.attachReconciliation(reconciliation);
server.on("request", createApp(mqtt, { frontend: vite?.middlewares }));
const io = new Server(server, { cors: { origin: config.origin } });
io.on("connection", (socket) =>
  socket.emit("device:state", mqtt.state.snapshot()),
);
mqtt.start((state) => io.emit("device:state", state));
server.listen(config.port, () =>
  console.log(
    `SEPCS ${development ? "development" : "production"} http://127.0.0.1:${config.port}`,
  ),
);
let closing = false;
for (const signal of ["SIGINT", "SIGTERM"])
  process.once(signal, async () => {
    if (closing) return;
    closing = true;
    reconciliation.stop();
    await mqtt.stop();
    await vite?.close();
    io.close();
    server.close();
  });

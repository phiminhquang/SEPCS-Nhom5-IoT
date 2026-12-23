import { cameraPhotoModel } from "../models/cameraPhotoModel.js";
import mqtt from "mqtt";
import { randomUUID } from "node:crypto";
import { config } from "../config/env.js";
import { createDeviceState } from "../models/deviceState.js";
// connect: cho phep test truyen client MQTT gia (mac dinh mqtt.connect that)
export function createMqttService({ connect = (url, opts) => mqtt.connect(url, opts), settings = config } = {}) {
  const state = createDeviceState();
  let client = null;
  let commandSequence = 0;
  function prepare(command, id, expectedBoot) {
    const p = state.snapshot().payload;
    if (expectedBoot && p?.deviceBootId !== expectedBoot)
      throw Object.assign(
        Error("ESP đã khởi động lại. Cần kiểm tra trạng thái mới."),
        { status: 409 },
      );
    if (!p?.deviceBootId) return command;
    commandSequence = Math.max(
      commandSequence + 1,
      Date.now() * 1000,
      (p.lastCommandSeq || 0) + 1,
    );
    if (!Number.isSafeInteger(commandSequence))
      throw Object.assign(Error("Không cấp được số lệnh hợp lệ"), {
        status: 503,
      });
    return {
      ...command,
      targetBootId: p.deviceBootId,
      commandSeq: commandSequence,
    };
  }
  let notify = () => {};
  let reconciliation = null;
  return {
    state,
    prepare,
    attachReconciliation(service) {
      reconciliation = service;
    },
    start(onState) {
      notify = onState;
      if (!settings.mqttEnabled || !settings.mqttHost) return;
      const scheme = settings.mqttTls === false ? "mqtt" : "mqtts";
      client = connect(`${scheme}://${settings.mqttHost}:${settings.mqttPort}`, {
        username: settings.mqttUser,
        password: settings.mqttPass,
        clientId: `sepcs-api-${randomUUID()}`,
      });
      client.on("connect", () =>
        client.subscribe([
          `${config.prefix}/status`,
          `${config.prefix}/lwt`,
          `${config.prefix}/alert_photo`,
          `${config.prefix}/ack`,
        ]),
      );
      client.on("error", () => console.error("Kết nối MQTT gặp lỗi"));
      client.on("message", (topic, buffer, packet) => {
        if (buffer.length > 2 * 1024 * 1024) return;
        if (topic.endsWith("/ack")) {
          try {
            reconciliation?.ack(
              JSON.parse(buffer.toString()),
              packet.retain === true,
            );
          } catch {}
          return;
        }
        if (topic.endsWith("/alert_photo")) {
          try {
            cameraPhotoModel.ingest(JSON.parse(buffer.toString()));
          } catch {}
          return;
        }
        if (topic.endsWith("/lwt")) state.setLwt(buffer.toString());
        else {
          try {
            const accepted = state.ingest(JSON.parse(buffer.toString()), {
              retained: packet.retain,
            });
            if (!accepted) return;
          } catch {
            return;
          }
        }
        const snapshot = state.snapshot();
        reconciliation?.observe(snapshot);
        notify(snapshot);
      });
    },
    async requestAck(command) {
      if (!client?.connected || !state.snapshot().online) return;
      await new Promise((resolve, reject) => {
        const timer = setTimeout(
          () => reject(Error("ACK_QUERY_TIMEOUT")),
          5000,
        );
        client.publish(
          `${config.prefix}/control`,
          JSON.stringify({
            ackRequest: command.id,
            targetBootId: command.target_boot_id,
            commandSeq: Number(command.sent_command_seq),
          }),
          { qos: 1, retain: false },
          (e) => {
            clearTimeout(timer);
            e ? reject(e) : resolve();
          },
        );
      });
    },
    async publish(command, requestedId) {
      if (!client?.connected || !state.snapshot().online)
        throw Object.assign(new Error("Thiết bị hoặc MQTT chưa trực tuyến"), {
          status: 503,
        });
      const targetBootId = state.snapshot().payload?.deviceBootId;
      if (command.targetBootId && command.targetBootId !== targetBootId)
        throw Object.assign(
          Error("ESP đã khởi động lại. Thử lại sau khi có trạng thái mới."),
          { status: 409 },
        );
      const commandId = requestedId || randomUUID();
      await new Promise((resolve, reject) => {
        const timeout = setTimeout(
          () =>
            reject(
              Object.assign(new Error("Chưa xác định kết quả gửi MQTT"), {
                status: 504,
              }),
            ),
          5000,
        );
        client.publish(
          `${config.prefix}/control`,
          JSON.stringify({
            ...(command.commandSeq ? command : prepare(command, commandId)),
            commandId,
          }),
          { qos: 1, retain: false },
          (e) => {
            clearTimeout(timeout);
            e ? reject(e) : resolve();
          },
        );
      });
      return {
        commandId,
        status: "PUBLISHED",
        message: "Đã gửi lệnh. Chờ trạng thái thực tế từ thiết bị.",
      };
    },
    connected() {
      return !!client?.connected;
    },
    stop() {
      return client?.endAsync();
    },
  };
}

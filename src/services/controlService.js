import { randomUUID } from "node:crypto";
import { parkingModel } from "../models/parkingModel.js";
export function createControlService(mqtt, makeModel = parkingModel) {
  return {
    async execute(token, payload) {
      const device = mqtt.state.snapshot();
      if (!mqtt.connected() || !device.online)
        throw Object.assign(Error("Thiết bị hoặc MQTT chưa trực tuyến"), {
          status: 503,
        });
      const model = makeModel(token),
        id = randomUUID();
      await model.queueControl(id, payload);
      const command = await model.claim(id);
      if (!command)
        throw Object.assign(Error("Không nhận được quyền gửi lệnh"), {
          status: 409,
        });
      try {
        const envelope = mqtt.prepare
          ? mqtt.prepare(payload, id, device.payload?.deviceBootId)
          : payload;
        if (envelope.targetBootId)
          await model.bindBoot(id, envelope.targetBootId, envelope.commandSeq);
        await mqtt.publish(envelope, id);
      } catch {
        await model.finish(id, "UNKNOWN");
        return {
          commandId: id,
          status: "UNKNOWN",
          message:
            "Chưa rõ kết quả gửi. Kiểm tra trang Đối chiếu lệnh trước khi thử thao tác khác.",
        };
      }
      await model.finish(id, "PUBLISHED");
      return {
        commandId: id,
        status: "PUBLISHED",
        message:
          "Broker đã nhận lệnh. ACK từ ESP và trạng thái thực tế được theo dõi riêng.",
      };
    },
  };
}

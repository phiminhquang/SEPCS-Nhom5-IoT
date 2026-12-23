import { randomUUID } from "node:crypto";
import { cameraRequest } from "./cameraService.js";
import { cameraPhotoModel } from "../models/cameraPhotoModel.js";
import { parkingModel } from "../models/parkingModel.js";
function fail(status, message) {
  throw Object.assign(new Error(message), { status });
}
export function assertDeviceAction(action, slotId, snapshot) {
  if (!["start-session", "stop-charge", "finish-session"].includes(action))
    fail(400, "Thao tác không được hỗ trợ");
  if (!snapshot.online) fail(503, "Thiết bị chưa có dữ liệu trực tuyến đủ mới");
  const slot = snapshot.payload.slots.find((s) => s.id === slotId);
  if (!slot) fail(503, "Chưa có dữ liệu ô đỗ");
  if (action === "stop-charge") return;
  if (action === "finish-session") {
    if (slot.occupied || slot.status !== "EMPTY" || slot.chargePower !== 0)
      fail(409, "Chỉ kết thúc phiên khi xe đã rời ô và công suất sạc bằng 0");
    return;
  }
  const p = snapshot.payload;
  if (
    p.latched !== false ||
    !["NORMAL", "WARNING", "FAULT"].includes(p.state) ||
    p.priorityLevel === "P0"
  )
    fail(409, "Thiết bị đang khóa an toàn hoặc chưa có đủ trạng thái an toàn");
  if (!slot.occupied || !["PARKED", "CHARGING"].includes(slot.status))
    fail(409, "Chưa xác nhận có xe tại ô");
  if (typeof p.camFusion !== "boolean")
    fail(409, "Chưa có trạng thái kết hợp camera từ thiết bị");
  if (p.camFusion) {
    if (p.camOccluded === true && slot.status !== "CHARGING")
      fail(409, "Camera bị che, thiết bị đang chặn yêu cầu sạc mới");
    if (
      p.camOccluded !== true &&
      (p.camOccluded !== false ||
        slot.alignment !== "ALIGNED" ||
        slot.cable !== "CONNECTED")
    )
      fail(409, "Xe cần đúng vạch và súng sạc đã kết nối");
  } else if (slot.ultraOk !== true) {
    fail(409, "Cảm biến xác nhận xe chưa sẵn sàng cho chế độ độc lập");
  }
  if (slot.tempOk !== true) fail(409, "Cảm biến nhiệt độ ô đỗ chưa sẵn sàng");
}
async function verifyDeviceOrAlert(action, slotId, device) {
  try {
    assertDeviceAction(action, slotId, device);
  } catch (error) {
    const slot = device.payload?.slots.find((s) => s.id === slotId);
    const badAlign =
      ["MISALIGNED", "TILTED"].includes(slot?.alignment) ||
      slot?.alignBlocked === true;
    if (
      action === "start-session" &&
      device.online &&
      device.payload.camFusion &&
      device.payload.camOccluded === false &&
      slot?.occupied &&
      badAlign
    ) {
      const alignment = slot.alignment === "TILTED" ? "TILTED" : "MISALIGNED";
      try {
        // The Python Hub owns capture and email dispatch. Await briefly so the 409 carries the single-slot proof photo.
        const result = await cameraRequest(
          "/api/camera-snapshot",
          { slotId, alignment, userChargeAttempt: true },
          2500,
        );
        const raw = result?.alert;
        if (raw && cameraPhotoModel.ingest(raw)) {
          error.alert = {
            slotId: raw.slotId,
            alignment: raw.alignment || alignment,
            reason: raw.reason || error.message,
            timeText: raw.timeText || "",
            imageDataUrl: raw.imageDataUrl || "",
          };
        }
      } catch {}
    }
    throw error;
  }
}
const GUEST_TTL_MS = 10 * 60 * 1000;
const GUEST_MAX_ENTRIES = 1000;
// Serialize operations for one slot within this backend
export function createParkingService(mqtt, makeModel = parkingModel) {
  const locks = new Map();
  const guestRequests = new Map();
  function pruneGuestRequests(now = Date.now()) {
    for (const [id, entry] of guestRequests) {
      if (now - entry.at > GUEST_TTL_MS) guestRequests.delete(id);
    }
    while (guestRequests.size > GUEST_MAX_ENTRIES) {
      guestRequests.delete(guestRequests.keys().next().value);
    }
  }
  async function exclusive(key, work) {
    const previous = locks.get(key) || Promise.resolve();
    let release;
    const next = new Promise((resolve) => {
      release = resolve;
    });
    locks.set(key, next);
    await previous;
    try {
      return await work();
    } finally {
      release();
      if (locks.get(key) === next) locks.delete(key);
    }
  }
  return {
    async publicSummary() {
      const slots = await makeModel().publicSummary();
      return { slots, device: mqtt.state.snapshot() };
    },
    async reportMisaligned(slotId) {
      const device = mqtt.state.snapshot();
      if (!device.online)
        fail(503, "Thiết bị chưa có dữ liệu trực tuyến đủ mới");
      const slot = device.payload?.slots?.find((s) => s.id === slotId);
      if (!slot) fail(503, "Chưa có dữ liệu ô đỗ");
      const badAlign =
        ["MISALIGNED", "TILTED"].includes(slot.alignment) ||
        slot.alignBlocked === true;
      if (!badAlign)
        fail(409, `Ô ${slotId} hiện không ở trạng thái đỗ lệch.`);
      const alignment = slot.alignment === "TILTED" ? "TILTED" : "MISALIGNED";
      const alVi = alignment === "TILTED" ? "đỗ chéo" : "đỗ lệch vạch";
      const defaultReason = `Ô ${slotId} đang ${alVi}. Vui lòng di chuyển xe đỗ thẳng đúng lại vị trí giữa vạch sơn — hệ thống sẽ tự động cấp sạc ngay khi đỗ đúng.`;
      let alert = {
        slotId,
        alignment,
        reason: defaultReason,
        timeText: new Date().toLocaleTimeString("vi-VN"),
        imageDataUrl: "",
      };
      try {
        const result = await cameraRequest(
          "/api/camera-snapshot",
          { slotId, alignment, userChargeAttempt: true },
          3500,
        );
        const raw = result?.alert;
        if (raw) {
          try {
            cameraPhotoModel.ingest(raw);
          } catch {}
          alert = {
            slotId: raw.slotId || slotId,
            alignment: raw.alignment || alignment,
            reason: defaultReason,
            timeText: raw.timeText || alert.timeText,
            imageDataUrl: raw.imageDataUrl || "",
          };
        }
      } catch {}
      return { ok: true, slotId, alignment, alert };
    },
    async executeGuest(action, body) {
      if (!["start-session", "stop-charge"].includes(action))
        fail(400, "Thao tác không hợp lệ cho chế độ khách");
      // Always lock requestId before slotId to prevent deadlock across concurrent retries.
      return exclusive(`guest-req:${body.requestId}`, () =>
        exclusive(body.slotId, async () => {
          pruneGuestRequests();
          const previous = guestRequests.get(body.requestId);
          if (previous) {
            if (previous.action !== action || previous.slotId !== body.slotId)
              fail(409, "Mã yêu cầu đã được dùng cho một thao tác khác");
            return { ...previous.result, replayed: true };
          }
          const device = mqtt.state.snapshot();
          await verifyDeviceOrAlert(action, body.slotId, device);
          let slots;
          try {
            slots = await makeModel().publicSummary();
          } catch (error) {
            if (error?.status === 503) throw error;
            fail(
              503,
              "Không kiểm tra được trạng thái ô đỗ. Tạm chặn thao tác ở chế độ khách.",
            );
          }
          const meta = Array.isArray(slots)
            ? slots.find((s) => s.id === body.slotId)
            : null;
          if (!meta)
            fail(503, "Không xác minh được trạng thái ô đỗ từ cơ sở dữ liệu");
          if (meta.hasSession || meta.reserved)
            fail(409, "Ô đỗ đang được một tài khoản khác sử dụng");
          if (!mqtt.connected()) fail(503, "MQTT chưa kết nối");
          const payload = {
            slotId: body.slotId,
            pillarState: action === "start-session" ? "CHARGING" : "STOP",
          };
          const commandId = randomUUID();
          const envelope = mqtt.prepare
            ? mqtt.prepare(payload, commandId, device.payload?.deviceBootId)
            : payload;
          let result;
          try {
            await mqtt.publish(envelope, commandId);
            result = {
              commandId,
              status: "PUBLISHED",
              guest: true,
              slotId: body.slotId,
              message:
                "Đã gửi lệnh ở chế độ khách (không lưu lịch sử cá nhân). Trạng thái sạc thực tế được lấy từ thiết bị.",
            };
          } catch (error) {
            if (error?.status === 409 || error?.status === 503) throw error;
            result = {
              commandId,
              status: "UNKNOWN",
              guest: true,
              slotId: body.slotId,
              message:
                "Chưa xác định kết quả gửi lệnh. Kiểm tra trạng thái thiết bị trước khi thao tác tiếp.",
            };
          }
          guestRequests.set(body.requestId, {
            action,
            slotId: body.slotId,
            result,
            at: Date.now(),
          });
          pruneGuestRequests();
          return result;
        }),
      );
    },
    async bootstrap(token) {
      const model = makeModel(token);
      const [slots, sessions, commands] = await Promise.all([
        model.summary(),
        model.sessions(),
        model.commands(),
      ]);
      return { slots, sessions, commands, device: mqtt.state.snapshot() };
    },
    async setTargetSoc(slotId, targetSoc, token) {
      if (![80, 90, 100].includes(targetSoc))
        fail(400, "Mốc pin mục tiêu chỉ chấp nhận 80%, 90% hoặc 100%");
      return exclusive(slotId, async () => {
        const device = mqtt.state.snapshot();
        if (!device.online)
          fail(503, "Thiết bị chưa có dữ liệu trực tuyến đủ mới");
        const slot = device.payload?.slots?.find((s) => s.id === slotId);
        if (!slot) fail(503, "Chưa có dữ liệu ô đỗ");
        if (!slot.occupied && slot.status !== "CHARGING")
          fail(409, "Chưa có xe tại ô đỗ để áp dụng mốc pin");
        const model = makeModel(token);
        const slots = await model.summary();
        const meta = Array.isArray(slots)
          ? slots.find((s) => s.id === slotId)
          : null;
        if (meta && ((meta.hasSession && !meta.sessionByMe) || (meta.reserved && !meta.reservedByMe)))
          fail(409, "Ô đỗ đang được tài khoản khác sử dụng");
        if (!mqtt.connected()) fail(503, "MQTT chưa kết nối");
        const commandId = randomUUID();
        const payload = { slotId, targetSoc };
        const envelope = mqtt.prepare
          ? mqtt.prepare(payload, commandId, device.payload?.deviceBootId)
          : payload;
        await mqtt.publish(envelope, commandId);
        return {
          ok: true,
          commandId,
          slotId,
          targetSoc,
          status: "PUBLISHED",
          message: `Đã gửi mốc sạc ${targetSoc}% cho ô ${slotId}.`,
        };
      });
    },
    async execute(action, body, token) {
      return exclusive(body.slotId, async () => {
        const model = makeModel(token);
        const previous = await model.request(body.requestId);
        if (previous) {
          const f = previous.fingerprint;
          if (
            f.action !== action ||
            f.slotId !== body.slotId ||
            f.targetSoc !== body.targetSoc
          )
            fail(409, "Mã yêu cầu đã được dùng cho một thao tác khác");
          // Replays report the durable command state. They never publish again.
          if (previous.result.commandId) {
            const current = await model.command(previous.result.commandId);
            return {
              ...previous.result,
              status: current.ack_status
                ? "ACK_RESOLVED"
                : current.dispatch_state,
              ackStatus: current.ack_status,
              replayed: true,
              message: current.ack_status
                ? "ESP đã phản hồi lệnh cũ. Kiểm tra trạng thái thiết bị trước khi gửi thao tác mới."
                : undefined,
            };
          }
          return { ...previous.result, replayed: true };
        }
        const device = mqtt.state.snapshot();
        await verifyDeviceOrAlert(action, body.slotId, device);
        if (
          ["start-session", "stop-charge"].includes(action) &&
          !mqtt.connected()
        )
          fail(503, "MQTT chưa kết nối");
        const result = await model.action(action, body);
        if (!result.commandId) return result;
        const command = await model.claim(result.commandId);
        if (!command)
          return {
            ...result,
            status: (await model.command(result.commandId)).dispatch_state,
          };
        try {
          const outPayload =
            action === "start-session"
              ? {
                  ...command.payload,
                  targetSoc: [80, 90, 100].includes(Number(body.targetSoc))
                    ? Number(body.targetSoc)
                    : 100,
                }
              : command.payload;
          const envelope = mqtt.prepare
            ? mqtt.prepare(outPayload, command.id, device.payload?.deviceBootId)
            : outPayload;
          if (envelope.targetBootId && model.bindBoot)
            await model.bindBoot(
              command.id,
              envelope.targetBootId,
              envelope.commandSeq,
            );
          await mqtt.publish(envelope, command.id);
        } catch {
          await model.finish(command.id, "UNKNOWN");
          return {
            ...result,
            status: "UNKNOWN",
            message:
              "Chưa xác định kết quả gửi lệnh. Kiểm tra trạng thái thiết bị trước khi thao tác tiếp.",
          };
        }
        // If this write fails, SENDING remains visible
        await model.finish(command.id, "PUBLISHED");
        return {
          ...result,
          status: "PUBLISHED",
          message: "Đã gửi lệnh. Trạng thái sạc thực tế được lấy từ thiết bị.",
        };
      });
    },
  };
}

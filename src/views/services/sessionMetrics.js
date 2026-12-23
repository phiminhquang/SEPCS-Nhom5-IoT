export function commandAckLabel(command) {
  return (
    {
      PROCESSED: "ESP đã xử lý lệnh",
      BOOT_MISMATCH: "ESP từ chối: phiên khởi động đã đổi",
      BOOT_CHANGED: "ESP khởi động lại, chưa rõ kết quả cũ",
      STALE_COMMAND: "ESP từ chối lệnh cũ",
    }[command.ack_status] || "Chưa có ACK từ ESP"
  );
}
export const ESTIMATED_POWER_KW = 7.2;
export function hasMeasuredEnergy(session) {
  return (
    session?.energy_kwh !== null &&
    session?.energy_kwh !== undefined &&
    session?.energy_valid !== false &&
    Number.isFinite(Number(session.energy_kwh))
  );
}
export function estimateSessionEnergyKwh(
  session,
  powerKw = ESTIMATED_POWER_KW,
) {
  if (!session) return null;
  const observedSec = Number(session.charging_seconds);
  if (Number.isFinite(observedSec) && observedSec > 0)
    return (observedSec / 3600) * powerKw;
  if (!session.ended_at) return null;
  const start = Date.parse(session.requested_at);
  const end = Date.parse(session.ended_at);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start)
    return null;
  return ((end - start) / 3600000) * powerKw;
}
export function metric(value, unit, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value)))
    return "—";
  return `${Number(value).toFixed(digits)} ${unit}`;
}

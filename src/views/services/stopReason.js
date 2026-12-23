// Nhan "Ly do dung" cua phien sac (charging_sessions.stop_reason).
// Tu 21/12/2026 10:07 (gio VN) Hub ghi ly do chi tiet theo ESP32: FULL / MANUAL / CABLE_UNPLUGGED / RELAY_TRIP.
// Truoc moc nay MANUAL la gia tri GOP CHUNG "day pin / rut sung / dung tay" -> khong duoc hien la "Nguoi dung dung sac".
export const STOP_REASON_DETAIL_SINCE = "2026-12-21T03:07:00Z";

export const STOP_REASON_LABELS = {
  VEHICLE_DEPARTED: "Xe rời ô",
  SAFETY_TRIP: "Ngắt an toàn PCCC",
  FULL: "Đã sạc đầy (đạt mốc)",
  MANUAL: "Người dùng dừng sạc",
  CABLE_UNPLUGGED: "Rút súng sạc đột ngột",
  RELAY_TRIP: "Sự cố relay / ngắt nguồn",
};

export const LEGACY_MANUAL_LABEL = "Dừng khi xe còn trong ô (dữ liệu cũ: đầy pin / rút súng / dừng tay)";

export function isLegacyStopReason(row) {
  const t = Date.parse((row && (row.ended_at || row.started_at)) || "");
  return Number.isFinite(t) && t < Date.parse(STOP_REASON_DETAIL_SINCE);
}

export function stopReasonLabel(value, row) {
  if (value === null || value === undefined || value === "") return "—";
  if (value === "MANUAL" && isLegacyStopReason(row)) return LEGACY_MANUAL_LABEL;
  return STOP_REASON_LABELS[value] || String(value);
}

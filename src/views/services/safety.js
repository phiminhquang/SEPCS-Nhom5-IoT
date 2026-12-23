// Doc nguon gay ngat khan P0
// tripSources: bit 1 = thu cong, 2 = camera bao chay, 4 = nhiet / tang nhiet nhanh, 8 = khi gas. Bo cu gui 0 = chua ro.
const TRIP_CAUSES = [
  "Dừng khẩn cấp thủ công",
  "Camera AI báo cháy/khói",
  "Quá nhiệt ≥ 60 °C / tăng nhiệt nhanh",
  "Khí gas nguy hiểm",
];

export function isTripped(p) {
  return Boolean(
    p?.emergency || p?.latched || p?.state === "TRIPPED" || p?.priorityLevel === "P0",
  );
}

export function tripCauses(p) {
  const mask = Number(p?.tripSources);
  if (!Number.isInteger(mask) || mask < 1 || mask > 15) return [];
  return TRIP_CAUSES.filter((_, i) => mask & (1 << i));
}

export function tripLabel(p) {
  const causes = tripCauses(p);
  return causes.length
    ? "PCCC · " + causes.join(" + ")
    : p?.priorityReason || "PCCC · Chưa xác định nguồn ngắt";
}

// "OK" | "OCCLUDED" | "LOST"
export function cameraState(p) {
  if (!p) return "LOST";
  if (p.camFusion !== true) return "LOST";
  return p.camOccluded === true ? "OCCLUDED" : "OK";
}

export function cameraLabel(p) {
  const st = cameraState(p);
  if (st === "LOST")
    return "Mất tín hiệu Camera AI · ESP32 tự vận hành, sạc tối đa 50%";
  if (st === "OCCLUDED")
    return "Camera AI bị che · ESP32 tự vận hành, sạc tối đa 50%";
  return "";
}

// Ly do uu tien tu ESP32 (ASCII khong dau) -> tieng Viet co dau de hien thi tren Web
const REASON_VI = [
  [/^Dang dong bo Camera AI \/ do lech/i, "Đang đồng bộ Camera AI / độ lệch"],
  [/^Standby Zero-Power \((\d)\/4 xe[^)]*\)/i, "Chờ xe · tiết kiệm điện ($1/4 xe)"],
  [/^Canh bao khi gas/i, "Cảnh báo khí gas"],
  [/^Canh bao nhiet do cao/i, "Cảnh báo nhiệt độ cao"],
  [/^Canh bao nhiet\/khi gas/i, "Cảnh báo nhiệt / khí gas"],
  [/^Cho cam day sac tai (.+)$/i, "Chờ cắm dây sạc tại $1"],
  [/^Dang xac nhan do xe: ?(.*)$/i, "Đang xác nhận xe đỗ: $1"],
  [/^Tu choi cap sac (.+?) do do lech\/cheo/i, "Từ chối cấp sạc $1 do đỗ lệch/chéo"],
  [/^Dang chay lenh dieu khien thu cong.*/i, "Đang chạy lệnh điều khiển thủ công (Web / Serial)"],
  [/^Khoa an toan sau Reset.*/i, "Khóa an toàn sau reset · chờ lệnh Cấp điện lại"],
  [/^Loi cam bien nhiet 4\/4 o.*/i, "Lỗi cảm biến nhiệt 4/4 ô · ngắt toàn bãi"],
  [/^Mat Camera AI.*/i, "Mất Camera AI · siêu âm + xung mồi, sạc tối đa 50%"],
];

export function reasonLabel(p) {
  const raw = String(p?.priorityReason || "").trim();
  if (!raw) return "";
  for (const [re, vi] of REASON_VI) if (re.test(raw)) return raw.replace(re, vi);
  return raw;
}

// Trang thai tram chi theo NGUONG AN TOAN (cung nguong voi firmware esp32/esp_slave):
// nhiet do cao nhat: >= 40 C canh bao, >= 50 C cao, >= 60 C ngat PCCC; khi gas: >= 40% canh bao, >= 50% cao, >= 60% (2220 ADC) ngat PCCC (22/12)
export const SAFETY_LIMITS = { tempWarn: 40, tempHigh: 50, tempDanger: 60, gasWarn: 40, gasHigh: 50, gasDanger: 60 };

export function stationSafety(p) {
  if (!p) return { level: "unknown", label: "—" };
  if (isTripped(p)) return { level: "danger", label: tripLabel(p).replace(/^PCCC · /, "Ngắt khẩn · ") };
  const t = Number.isFinite(Number(p.temperature)) && p.temperature !== null ? Number(p.temperature) : null;
  const g = Number.isFinite(Number(p.gas_pct ?? p.gasPct)) ? Number(p.gas_pct ?? p.gasPct) : null;
  const L = SAFETY_LIMITS;
  const parts = [];
  if (t !== null) parts.push(`${t.toFixed(1)} °C`);
  if (g !== null) parts.push(`khí ${g}%`);
  const tail = parts.length ? " · " + parts.join(" · ") : "";
  if (t !== null && t >= L.tempDanger) return { level: "danger", label: "Nguy hiểm · quá nhiệt" + tail };
  if (g !== null && g >= L.gasDanger) return { level: "danger", label: "Nguy hiểm · rò khí" + tail };
  if ((t !== null && t >= L.tempHigh) || (g !== null && g >= L.gasHigh))
    return { level: "high", label: "Cảnh báo cao" + tail };
  if ((t !== null && t >= L.tempWarn) || (g !== null && g >= L.gasWarn))
    return { level: "warn", label: "Cảnh báo" + tail };
  const faults = [];
  if (p.temp_ok === false || t === null) faults.push("nhiệt");
  if (p.gas_ok === false || g === null) faults.push("khí");
  if (faults.length) return { level: "warn", label: `Lỗi cảm biến ${faults.join(" + ")}` + tail };
  return { level: "safe", label: "An toàn" + tail };
}

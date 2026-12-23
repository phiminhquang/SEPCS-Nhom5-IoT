import test from "node:test";
import assert from "node:assert/strict";
import {
  LEGACY_MANUAL_LABEL,
  STOP_REASON_DETAIL_SINCE,
  isLegacyStopReason,
  stopReasonLabel,
} from "../../src/views/services/stopReason.js";

test("phien MANUAL truoc 21/12/2026 10:07 (gio VN) hien nhan gop chung, sau moc hien 'Nguoi dung dung sac'", () => {
  assert.equal(STOP_REASON_DETAIL_SINCE, "2026-12-21T03:07:00Z");
  const old = { started_at: "2026-12-20T14:00:00Z", ended_at: "2026-12-20T15:00:00Z" };
  const fresh = { started_at: "2026-12-21T03:20:00Z", ended_at: "2026-12-21T03:26:11Z" };
  assert.equal(isLegacyStopReason(old), true);
  assert.equal(isLegacyStopReason(fresh), false);
  assert.equal(stopReasonLabel("MANUAL", old), LEGACY_MANUAL_LABEL);
  assert.equal(stopReasonLabel("MANUAL", fresh), "Người dùng dừng sạc");
  // Phien chua ket thuc: dung started_at
  assert.equal(isLegacyStopReason({ started_at: "2026-12-19T00:00:00Z" }), true);
});

test("cac ly do chi tiet moi va gia tri la", () => {
  const row = { ended_at: "2026-12-21T04:00:00Z" };
  assert.equal(stopReasonLabel("FULL", row), "Đã sạc đầy (đạt mốc)");
  assert.equal(stopReasonLabel("CABLE_UNPLUGGED", row), "Rút súng sạc đột ngột");
  assert.equal(stopReasonLabel("RELAY_TRIP", row), "Sự cố relay / ngắt nguồn");
  assert.equal(stopReasonLabel("SAFETY_TRIP", row), "Ngắt an toàn PCCC");
  assert.equal(stopReasonLabel("VEHICLE_DEPARTED", row), "Xe rời ô");
  // Gia tri cu khong phai MANUAL van giu nguyen nghia
  assert.equal(stopReasonLabel("VEHICLE_DEPARTED", { ended_at: "2026-12-01T00:00:00Z" }), "Xe rời ô");
  assert.equal(stopReasonLabel("XYZ", row), "XYZ");
  assert.equal(stopReasonLabel(null, row), "—");
  assert.equal(stopReasonLabel("", row), "—");
  // Khong co thoi gian hop le -> khong coi la du lieu cu
  assert.equal(stopReasonLabel("MANUAL", {}), "Người dùng dừng sạc");
  assert.equal(stopReasonLabel("MANUAL", undefined), "Người dùng dừng sạc");
});

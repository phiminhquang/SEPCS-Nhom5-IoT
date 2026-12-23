// Route /api/notify/desktop, tinh nang luong phien sac, cookie refresh.
import test from "node:test";
import assert from "node:assert/strict";
import request from "supertest";
import { createApp } from "../../src/app.js";
import { createDeviceState } from "../../src/models/deviceState.js";
import { config } from "../../src/config/env.js";
import { commandAckLabel, estimateSessionEnergyKwh, hasMeasuredEnergy, metric } from "../../src/views/services/sessionMetrics.js";
import { assertCookieConfigured, setRefreshCookie, clearRefreshCookie } from "../../src/services/authCookieService.js";

const app = createApp({ connected: () => false, state: createDeviceState(), publish: () => {} });

test("notify/desktop: thieu tieu de -> 400; Hub tat -> ok:false; Hub bat -> chuyen tiep va loc URL", async (t) => {
  const saved = globalThis.fetch;
  t.after(() => (globalThis.fetch = saved));
  const sent = [];
  let hubUp = false;
  globalThis.fetch = async (url, init) => {
    if (!String(url).includes("/api/desktop-notify")) return saved(url, init);
    if (!hubUp) throw new Error("down");
    sent.push(JSON.parse(init.body));
    return new Response(JSON.stringify({ sent: true }), { status: 200 });
  };
  let r = await request(app).post("/api/notify/desktop").send({ title: "  " });
  assert.equal(r.status, 400);
  r = await request(app).post("/api/notify/desktop").send({ title: "Có xe" });
  assert.deepEqual(r.body, { ok: false, sent: false });
  hubUp = true;
  const cases = [
    ["/parking", "/parking"],
    ["//evil.example/x", "http://127.0.0.1:3001/"],
    ["http://localhost:3001/safety", "http://localhost:3001/safety"],
    ["http://example.com:3001/", "http://127.0.0.1:3001/"],
    ["khong phai url", "http://127.0.0.1:3001/"],
  ];
  for (const [url, expected] of cases) {
    r = await request(app).post("/api/notify/desktop")
      .send({ title: "T", body: "B", severity: "warn", key: "k", actionLabel: "Xem", force: 1, url });
    assert.deepEqual(r.body, { ok: true, sent: true });
    assert.equal(sent.at(-1).url, expected, url);
  }
  r = await request(app).post("/api/notify/desktop").send({ title: "T", severity: "bad" });
  assert.equal(sent.at(-1).severity, "ok");
  assert.equal(sent.at(-1).key, "T");
  assert.equal("actionLabel" in sent.at(-1), false);
});

test("sessionMetrics: nhan ACK, nang luong do / uoc tinh, dinh dang", () => {
  assert.equal(commandAckLabel({ ack_status: "PROCESSED" }), "ESP đã xử lý lệnh");
  assert.equal(commandAckLabel({ ack_status: "BOOT_MISMATCH" }), "ESP từ chối: phiên khởi động đã đổi");
  assert.equal(commandAckLabel({}), "Chưa có ACK từ ESP");
  assert.equal(hasMeasuredEnergy({ energy_kwh: 1.2 }), true);
  assert.equal(hasMeasuredEnergy({ energy_kwh: 1.2, energy_valid: false }), false);
  assert.equal(hasMeasuredEnergy(null), false);
  assert.equal(estimateSessionEnergyKwh(null), null);
  assert.equal(estimateSessionEnergyKwh({ charging_seconds: 3600 }, 7), 7);
  assert.equal(estimateSessionEnergyKwh({ requested_at: "2026-12-20T00:00:00Z" }), null);
  assert.equal(estimateSessionEnergyKwh({ requested_at: "2026-12-20T00:00:00Z", ended_at: "2026-12-20T00:30:00Z" }, 2), 1);
  assert.equal(estimateSessionEnergyKwh({ requested_at: "x", ended_at: "2026-12-20T00:30:00Z" }), null);
  assert.equal(metric(1.234, "kWh", 2), "1.23 kWh");
  assert.equal(metric(null, "kWh"), "—");
});

test("authCookieService: dat / xoa cookie va chan SameSite=None khong HTTPS", (t) => {
  const saved = { secure: config.cookieSecure, same: config.cookieSameSite };
  t.after(() => Object.assign(config, { cookieSecure: saved.secure, cookieSameSite: saved.same }));
  const res = { calls: [], cookie: (...a) => res.calls.push(["set", ...a]), clearCookie: (...a) => res.calls.push(["clear", ...a]) };
  config.cookieSecure = false;
  config.cookieSameSite = "lax";
  setRefreshCookie(res, "tok", 2000000000);
  clearRefreshCookie(res);
  assert.equal(res.calls[0][1], "sepcs_refresh");
  assert.equal(res.calls[0][3].httpOnly, true);
  assert.equal(res.calls[0][3].path, "/api/auth");
  assert.equal(res.calls[1][0], "clear");
  config.cookieSameSite = "none";
  assert.throws(() => assertCookieConfigured(), (e) => e.status === 503);
  assert.throws(() => setRefreshCookie(res, "tok", 1), (e) => e.status === 503);
  config.cookieSameSite = "weird";
  assert.throws(() => assertCookieConfigured(), (e) => e.status === 503);
});

test("stationSafety: trang thai tram chi theo nguong an toan", async () => {
  const { stationSafety, reasonLabel, tripLabel, cameraLabel } = await import("../../src/views/services/safety.js");
  const lv = (p) => stationSafety(p).level;
  assert.equal(lv(null), "unknown");
  assert.equal(lv({ temperature: 28.7, gas_pct: 15, temp_ok: true, gas_ok: true }), "safe");
  assert.equal(lv({ temperature: 42, gas_pct: 15 }), "warn");
  // 22/12: khi gas >= 40% canh bao, >= 50% cao, >= 60% PCCC
  assert.equal(lv({ temperature: 30, gas_pct: 45 }), "warn");
  assert.equal(lv({ temperature: 30, gas_pct: 55 }), "high");
  assert.equal(lv({ temperature: 30, gas_pct: 60 }), "danger");
  assert.equal(lv({ temperature: 30, gas_pct: 72 }), "danger");
  assert.equal(lv({ temperature: 51, gas_pct: 10 }), "high");
  assert.equal(lv({ temperature: 61, gas_pct: 15 }), "danger");
  assert.equal(lv({ temperature: 30, gas_pct: 91 }), "danger");
  assert.match(stationSafety({ temperature: 30, gas_pct: 91 }).label, /rò khí/);
  assert.match(stationSafety({ temperature: 30, gas_pct: 15, gas_ok: false }).label, /Lỗi cảm biến khí/);
  assert.match(stationSafety({ temperature: null, gas_pct: 15 }).label, /Lỗi cảm biến nhiệt/);
  assert.equal(lv({ state: "TRIPPED", tripSources: 8 }), "danger");
  assert.match(stationSafety({ state: "TRIPPED", tripSources: 8 }).label, /^Ngắt khẩn · Khí gas/);
  assert.equal(reasonLabel({ priorityReason: "Dang dong bo Camera AI / do lech" }), "Đang đồng bộ Camera AI / độ lệch");
  assert.equal(reasonLabel({}), "");
  assert.match(tripLabel({ tripSources: 0, priorityReason: "" }), /Chưa xác định/);
  assert.match(cameraLabel({ camFusion: false }), /Mất tín hiệu/);
  assert.match(cameraLabel({ camFusion: true, camOccluded: true }), /bị che/);
  assert.equal(cameraLabel({ camFusion: true }), "");
});

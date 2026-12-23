import test from "node:test";
import assert from "node:assert/strict";
import request from "supertest";
import { telemetry } from "./fixtures.js";
import { createApp } from "../../src/app.js";
import { createDeviceState } from "../../src/models/deviceState.js";
const service = {
  connected: () => false,
  state: createDeviceState(),
  publish: () => {
    throw Error("must not publish");
  },
};
const app = createApp(service);
test("health works without hardware", async () => {
  const r = await request(app).get("/api/health");
  assert.equal(r.status, 200);
  assert.equal(r.body.mqttConnected, false);
});
test("control requires authentication", async () => {
  const r = await request(app).post("/api/control").send({ action: "arm" });
  assert.equal(r.status, 401);
});
test("history requires authentication", async () => {
  assert.equal((await request(app).get("/api/sessions")).status, 401);
});
test("telemetry is not fabricated and expires", () => {
  let now = 0;
  const state = createDeviceState(() => now);
  assert.equal(state.snapshot().payload, null);
  assert.equal(state.snapshot().online, false);
  state.ingest(telemetry());
  assert.equal(state.snapshot().online, true);
  now = 15001;
  assert.equal(state.snapshot().online, false);
});
test("invalid telemetry leaves state intact", () => {
  const state = createDeviceState();
  assert.equal(state.ingest([]), false);
  assert.equal(state.snapshot().payload, null);
});

test("parking mutations require authentication", async () => {
  for (const action of [
    "reserve",
    "cancel-reservation",
    "start-session",
    "stop-charge",
    "finish-session",
  ]) {
    assert.equal(
      (
        await request(app)
          .post("/api/parking/" + action)
          .send({ slotId: "A01" })
      ).status,
      401,
    );
  }
});
test("guest parking endpoints enforce origin and schema validation", async () => {
  const valid = {
    slotId: "A01",
    requestId: "11111111-1111-4111-8111-111111111111",
  };
  assert.equal(
    (
      await request(app)
        .post("/api/parking/guest/start-session")
        .set("Origin", "https://evil.example")
        .send(valid)
    ).status,
    403,
  );
  assert.equal(
    (
      await request(app)
        .post("/api/parking/guest/stop-charge")
        .set("Sec-Fetch-Site", "cross-site")
        .send(valid)
    ).status,
    403,
  );
  for (const bad of [
    { slotId: "A05", requestId: valid.requestId },
    { ...valid, targetSoc: 80 },
    { slotId: "A01" },
  ]) {
    assert.equal(
      (
        await request(app)
          .post("/api/parking/guest/start-session")
          .send(bad)
      ).status,
      400,
    );
  }
});
test("profile mutation requires authentication", async () => {
  assert.equal(
    (await request(app).patch("/api/profile").send({ role: "admin" })).status,
    401,
  );
});
test("retained status cannot authorize control", () => {
  const state = createDeviceState();
  state.ingest(telemetry(), { retained: true });
  state.setLwt("online");
  assert.equal(state.snapshot().online, false);
  state.ingest(telemetry());
  assert.equal(state.snapshot().online, true);
});
test("partial or duplicate slot telemetry is rejected", () => {
  const state = createDeviceState();
  const partial = telemetry();
  partial.slots.pop();
  assert.equal(state.ingest(partial), false);
  const duplicate = telemetry();
  duplicate.slots[3].id = "A01";
  assert.equal(state.ingest(duplicate), false);
});
test("malformed JSON returns 400", async () => {
  const r = await request(app)
    .post("/api/auth/login")
    .set("Content-Type", "application/json")
    .send("{");
  assert.equal(r.status, 400);
});

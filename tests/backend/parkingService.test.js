import test from "node:test";
import assert from "node:assert/strict";
import {
  createParkingService,
  assertDeviceAction,
} from "../../src/services/parkingService.js";
import { parkedTelemetry, telemetry } from "./fixtures.js";
import { parkingActionSchema } from "../../src/validators/parking.js";
const body = {
  slotId: "A01",
  requestId: "11111111-1111-4111-8111-111111111111",
  targetSoc: 80,
};
function harness() {
  let online = true,
    publishes = 0,
    fail = false;
  const requests = new Map(),
    commands = new Map();
  const snapshot = { online: true, payload: parkedTelemetry() };
  const repo = {
    request: async (id) => requests.get(id),
    command: async (id) => commands.get(id),
    action: async (action, b) => {
      const result = { commandId: "cmd1", status: "QUEUED" };
      requests.set(b.requestId, {
        fingerprint: { action, slotId: b.slotId, targetSoc: b.targetSoc },
        result,
      });
      commands.set("cmd1", {
        id: "cmd1",
        dispatch_state: "QUEUED",
        payload: { slotId: b.slotId, pillarState: "CHARGING" },
      });
      return result;
    },
    claim: async (id) => {
      const c = commands.get(id);
      if (c.dispatch_state !== "QUEUED") return null;
      c.dispatch_state = "SENDING";
      return c;
    },
    finish: async (id, state) => {
      commands.get(id).dispatch_state = state;
    },
  };
  const mqtt = {
    state: { snapshot: () => snapshot },
    connected: () => online,
    publish: async () => {
      publishes++;
      await new Promise((r) => setTimeout(r, 5));
      if (fail) throw Error("network");
    },
  };
  return {
    service: createParkingService(mqtt, () => repo),
    requests,
    commands,
    snapshot,
    get publishes() {
      return publishes;
    },
    offline() {
      online = false;
      snapshot.online = false;
    },
    fail() {
      fail = true;
    },
  };
}
test("concurrent duplicate requests publish once", async () => {
  const h = harness();
  const result = await Promise.all([
    h.service.execute("start-session", body, "token"),
    h.service.execute("start-session", body, "token"),
  ]);
  assert.equal(h.publishes, 1);
  assert.equal(result[0].status, "PUBLISHED");
  assert.equal(result[1].replayed, true);
});
test("replay succeeds offline without issuing another command", async () => {
  const h = harness();
  await h.service.execute("start-session", body, "token");
  h.offline();
  const replay = await h.service.execute("start-session", body, "token");
  assert.equal(replay.status, "PUBLISHED");
  assert.equal(h.publishes, 1);
});
test("reusing a request id for another operation is rejected", async () => {
  const h = harness();
  await h.service.execute("start-session", body, "token");
  await assert.rejects(
    h.service.execute("stop-charge", body, "token"),
    (e) => e.status === 409,
  );
  assert.equal(h.publishes, 1);
});
test("ambiguous dispatch remains durable and does not republish", async () => {
  const h = harness();
  h.fail();
  const result = await h.service.execute("start-session", body, "token");
  assert.equal(result.status, "UNKNOWN");
  const retry = await h.service.execute("start-session", body, "token");
  assert.equal(retry.status, "UNKNOWN");
  assert.equal(h.publishes, 1);
});
test("offline device prevents starting a new session", async () => {
  const h = harness();
  h.offline();
  await assert.rejects(
    h.service.execute("start-session", body, "token"),
    (e) => e.status === 503,
  );
  assert.equal(h.requests.size, 0);
});
test("misalignment and obscured camera prevent charge request", () => {
  const p = parkedTelemetry();
  p.slots[0].alignment = "MISALIGNED";
  assert.throws(
    () =>
      assertDeviceAction("start-session", "A01", { online: true, payload: p }),
    (e) => e.status === 409,
  );
  p.slots[0].alignment = "ALIGNED";
  p.camOccluded = true;
  assert.throws(() =>
    assertDeviceAction("start-session", "A01", { online: true, payload: p }),
  );
});
test("stop remains possible during an emergency", () => {
  const p = parkedTelemetry();
  p.latched = true;
  p.priorityLevel = "P0";
  assert.doesNotThrow(() =>
    assertDeviceAction("stop-charge", "A01", { online: true, payload: p }),
  );
});
test("finish requires empty slot and zero charging power", () => {
  assert.throws(() =>
    assertDeviceAction("finish-session", "A01", {
      online: true,
      payload: parkedTelemetry(),
    }),
  );
  assert.doesNotThrow(() =>
    assertDeviceAction("finish-session", "A01", {
      online: true,
      payload: telemetry(),
    }),
  );
});
test("request validator rejects unknown slot and invalid SOC", () => {
  assert.equal(
    parkingActionSchema.validate({ ...body, slotId: "A05" }).error ===
      undefined,
    false,
  );
  assert.equal(
    parkingActionSchema.validate({ ...body, targetSoc: 101 }).error ===
      undefined,
    false,
  );
  assert.equal(
    parkingActionSchema.validate({ ...body, userId: "spoof" }).error ===
      undefined,
    false,
  );
});

test("firmware sensor-only fallback remains available when camera is offline", () => {
  const p = parkedTelemetry();
  p.camFusion = false;
  p.camOccluded = false;
  p.slots[0].alignment = "NONE";
  p.slots[0].cable = "NONE";
  assert.doesNotThrow(() =>
    assertDeviceAction("start-session", "A01", { online: true, payload: p }),
  );
  p.slots[0].ultraOk = false;
  assert.throws(() =>
    assertDeviceAction("start-session", "A01", { online: true, payload: p }),
  );
});
test("a fault in another slot does not disable a healthy slot", () => {
  const p = parkedTelemetry();
  p.state = "FAULT";
  p.priorityLevel = "P1";
  p.slots[1].tempOk = false;
  assert.doesNotThrow(() =>
    assertDeviceAction("start-session", "A01", { online: true, payload: p }),
  );
  p.slots[0].tempOk = false;
  assert.throws(() =>
    assertDeviceAction("start-session", "A01", { online: true, payload: p }),
  );
});
test("confirmed camera occupancy can operate when ultrasonic sensor is unavailable", () => {
  const p = parkedTelemetry();
  p.slots[0].ultraOk = false;
  assert.doesNotThrow(() =>
    assertDeviceAction("start-session", "A01", { online: true, payload: p }),
  );
});

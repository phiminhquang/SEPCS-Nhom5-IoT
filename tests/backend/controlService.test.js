import test from "node:test";
import assert from "node:assert/strict";
import { createControlService } from "../../src/services/controlService.js";
import { commandMatches } from "../../src/services/commandMatch.js";
test("admin control records its boot binding before publishing and keeps ACK separate", async () => {
  const events = [],
    boot = "a".repeat(32);
  let id;
  const model = {
    queueControl: async (i) => {
      id = i;
      events.push("queue");
    },
    claim: async () => ({ id }),
    bindBoot: async (i, b, seq) => {
      assert.equal(b, boot);
      assert.equal(seq, 9);
      events.push("bind");
    },
    finish: async (i, status) => events.push(status),
  };
  const mqtt = {
    connected: () => true,
    state: {
      snapshot: () => ({ online: true, payload: { deviceBootId: boot } }),
    },
    prepare: (payload) => ({ ...payload, targetBootId: boot, commandSeq: 9 }),
    publish: async () => events.push("publish"),
  };
  const result = await createControlService(mqtt, () => model).execute(
    "token",
    { gate: "OPEN" },
  );
  assert.equal(result.status, "PUBLISHED");
  assert.deepEqual(events, ["queue", "bind", "publish", "PUBLISHED"]);
  assert.equal(result.ack_status, undefined);
  mqtt.publish = async () => {
    throw Error("broker lost");
  };
  assert.equal(
    (
      await createControlService(mqtt, () => model).execute("token", {
        gate: "CLOSED",
      })
    ).status,
    "UNKNOWN",
  );
});
test("offline admin control cannot create a queued command", async () => {
  let called = false;
  await assert.rejects(
    createControlService(
      {
        connected: () => false,
        state: { snapshot: () => ({ online: false }) },
      },
      () => {
        called = true;
      },
    ).execute("token", { action: "arm" }),
    (e) => e.status === 503,
  );
  assert.equal(called, false);
});
test("manual reconciliation compares each supported actuator with actual telemetry", () => {
  const p = {
    state: "NORMAL",
    latched: false,
    actuators: { gate: "OPEN", fanLevel: 50, buzzer: "OFF" },
    slots: [],
  };
  assert.equal(commandMatches({ gate: "OPEN" }, p), true);
  assert.equal(commandMatches({ gate: "CLOSED" }, p), false);
  assert.equal(commandMatches({ fanLevel: 25 }, p), false);
  assert.equal(commandMatches({ fanLevel: -1 }, p), false);
  assert.equal(
    commandMatches({ fanLevel: -1 }, { actuators: { fanLevel: 0, fanMode: "AUTO" } }),
    true,
  );
  assert.equal(commandMatches({ action: "arm" }, p), true);
  assert.equal(commandMatches({ action: "reset" }, p), false);
});
